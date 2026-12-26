"""Read design profiles and export saved structural validation reports."""
from datetime import datetime, timezone
import json
from pathlib import Path

from rhinobeyond import paths
from rhinobeyond.query_output import query_output, validate_field_groups
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload
from . import design_codes
from .output import GROUPS, project, validation_result
from .store import validation_counts


def _render_validation_report(runs: list[dict]) -> str:
    """Markdown report of persisted analysis_02-validate_structure tool runs, newest first."""
    lines = [
        "# Structural validation report",
        "",
        f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
        f"by rhinobeyond. {len(runs)} run(s), newest first.",
        "",
        "## How a run works",
        "",
        "`analysis_02-validate_structure tool` extracts the referenced Rhino geometry through the bridge.",
        "With `engine='auto'`, line/frame models use **native** — RhinoBeyond's frame FEA.",
        "Its confidence depends on the material and supported checks. Explicit shell requests",
        "or confirmed shell-only input rejections use the Karamba route. Explicit `engine='native'`",
        "requires native analysis; `engine='karamba'` selects the Karamba route directly.",
        "The Karamba route tries:",
        "",
        "1. **api** — direct Karamba 3.1 solve (real FEA), confidence *high*;",
        "2. **template** — audited capsule GHX definition, confidence *medium*;",
        "3. **rule_based** — span/slenderness heuristics (UDL `w = load/span`,",
        "   `5wL^4/384EI`), confidence *low*. An estimate, not FEA.",
        "",
        "Native validation returns the selected design code, combinations and limits.",
        "PASS means the configured checks passed; it is not a structural safety certification.",
        "FAIL means a configured check failed; consult its verdict and warnings.",
        "PARTIAL PASS means at least one configured check passed and another needs review.",
        "UNREVIEWED means no configured check was confirmed. Earlier reports may say INDICATIVE.",
        "The applied load defaults to **10 kN** unless load_kn is given.",
        "",
        "## Runs",
        "",
        "| # | when (UTC) | type | method | confidence | span m | defl mm | limit mm | util | reactions kN | input objects | members | supports | solver elements | result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for run in runs:
        counts = validation_counts(run)
        metrics = validation_result(run.get("result") or {}).get("results", run if run.get("result") is None else {})
        metric_text = [f"{metrics[key]:.6g}" if isinstance(metrics.get(key), (int, float)) else "—"
                       for key in ("span_m", "max_deflection_mm", "deflection_limit_mm", "utilization_ratio", "reactions_kn")]
        lines.append(
            f"| {run['id']} | {run['ran_at'][:16].replace('T', ' ')} "
            f"| {run['structure_type']} | {run['analysis_method']} "
            f"| {run['confidence']} | {' | '.join(metric_text)} "
            f"| {counts['input_objects']} | {counts.get('members', '—')} | {counts.get('supports', '—')} "
            f"| {counts.get('solver_elements', '—')} | {_stored_review(run)} |"
        )
    lines.append("")
    lines.append("## Run details")
    for run in runs:
        saved = run.get("result") or {}
        counts = validation_counts(run)
        lines += [
            "",
            f"### Run {run['id']} — {run['structure_type']}, "
            f"{run['analysis_method']} ({_stored_review(run)})",
            "",
            f"- input: {counts['input_objects']} object(s), load {run['load_kn']:.1f} kN, "
            f"material {run['material']}",
            f"- verdict: {run['verdict']}",
        ]
        if saved.get("execution_status"):
            lines.append(f"- calculation: {saved['execution_status']}")
        for check in saved.get("checks") or []:
            outcome = check["status"].replace("_", " ").upper()
            measurements = ""
            if "value" in check:
                measurements = f" ({check['value']:.6g} {check['unit']}; limit {check['limit']:.6g} {check['unit']})"
            lines.append(f"- {check['id']}: {outcome}{measurements} — {check['reason']}")
        if run["warnings"]:
            lines.append("- warnings:")
            lines += [f"  - {w}" for w in run["warnings"]]
        if run.get("analysis") is None:
            lines.append("- applied analysis inputs: unknown (legacy history did not record them)")
        else:
            analysis = {key: value for key, value in run["analysis"].items() if key != "overlay"}
            lines += ["- applied analysis inputs:", "", "```json",
                      json.dumps(analysis, ensure_ascii=False, indent=2), "```"]
    lines += [
        "",
        "## Reading the numbers",
        "",
        '- **native** and **api** runs use finite element analysis. Their reactions_kn',
        '  should balance the modeled load for the reported load combination,',
        "  including enabled self-weight, floor and asset loads (equilibrium).",
        '- Known gaps in karambaCommon 3.1.60519 (issue #6): api-mode',
        '  max_deflection and per-element utilization may read 0.0 due to',
        '  signature drift — trust reactions and stability diagnostics;',
        '  cross-check deflection against the rule_based estimate.',
        '- rule_based results are labeled LOW CONFIDENCE for a reason: treat',
        '  them as sanity checks, not engineering.',
        "",
    ]
    return "\n".join(lines)


def _stored_review(run):
    status = (run.get("result") or {}).get("review_status") or run["status"]
    return status.replace("_", " ").upper()


def register(mcp, context):
    @public_tool(mcp, "analysis_01-list_design_codes")
    @query_output
    def list_design_codes(field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, GROUPS)
        return json.dumps(project(design_codes.listing(), field_groups))

    @public_tool(mcp, "analysis_04-export_structural_report")
    def export_structural_report(path: str = "", limit: int = 50, run_id: int | None = None) -> str:
        try:
            runs = context.retrieval_store.list_validation_runs(limit=limit, run_id=run_id)
            if not runs:
                if run_id is not None:
                    return json.dumps(error_payload(f"No structural validation run with ID {run_id} in this project."))
                return json.dumps(error_payload('No validation runs recorded yet - call analysis_02-validate_structure tool first.'))
            target = Path(path) if path else (
                paths.user_data_dir() / "reports" /
                f"structural-validation-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.md"
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_render_validation_report(runs), encoding="utf-8")
            return json.dumps({
                "status": "success",
                "path": str(target),
                "runs": len(runs),
                "latest_method": runs[0]["analysis_method"],
            })
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))
