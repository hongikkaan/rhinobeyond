"""Public planning summaries; persistence and revision snapshots remain complete."""
from almond_mcp.query_output import select_fields, requires_full_evidence
from almond_mcp.managed_paths import relative_output
from almond_mcp.plan.updates import PlanningUpdate
from datetime import datetime, timedelta, timezone
import json


PHASE_CORE = {"phase_id", "name", "status", "plan_count", "depends_on", "previous_id"}
AUDIT_FIELDS = {"created_at", "updated_at"}
PHASE_GROUPS = {
    "description": {"description"},
    "scope": set(),  # Preserve existing Phase list requests after file links move to Plan.
    "audit": AUDIT_FIELDS,
}
REVISION_GROUPS = {"audit": AUDIT_FIELDS}
STEP_HANDOFF_FIELDS = ("takeaways", "design_rationale")
FINAL_OUTPUT_GUIDE = (
    "최종 PDF가 필요하면 최신 회차를 정상 종료한 같은 연결에서 "
    "script_01-run_project_python tool 또는 script_02-run_rhino tool로 기존 회차 폴더에 내보내고 확인하세요."
)


def encode(payload: dict) -> str:
    """Planning handles are always visible; errors retain their original evidence."""
    value = payload if requires_full_evidence(payload) else relative_output(
        payload, verbatim_fields=STEP_HANDOFF_FIELDS)
    return json.dumps(value, ensure_ascii=False)


def update_ack(update: PlanningUpdate, kind: str, step_id: str = "") -> dict:
    """Report skips separately from persisted data; never claim a no-op was applied."""
    outcome = "no_change"
    if update.changed:
        outcome = "partial_success" if update.issues else "updated"
    keys = ("phase_id", "status") if kind == "phase" else ("plan_id", "status", "loop_no", "revision")
    result = {"status": outcome, "changed": update.changed,
              kind: {key: update.record[key] for key in keys}, "issues": update.issues}
    if step_id:
        step = next(item for item in update.record["steps"] if item["step_id"] == step_id)
        result["step"] = {"step_id": step_id, "status": step["status"]}
    if kind == "plan" and not step_id and update.plan_completed:
        result["next_step_guide"] = (
            "이 Plan에서만 사용했고 더 이상 필요 없는 객체·레이어·레이아웃·Named View를 정리하세요. "
            "해당 회차의 기존 파일 위치는 plan_05-get tool로 확인하세요."
        )
    return result


def kst_minute(value: str) -> str:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d-%H:%M")


def phase_detail(phase: dict, include_details: bool = False) -> dict:
    result = {"phase_id": phase["phase_id"], "type": "phase", "name": phase["name"], "status": phase["status"]}
    if include_details:
        result["phase"] = {key: phase[key] for key in ("description", "depends_on", "previous_id", "plan_titles")}
        if "legacy_file_candidates" in phase:
            result["phase"]["legacy_file_candidates"] = phase["legacy_file_candidates"]
    return result


def plan_detail(plan: dict, include_details: bool = False, *, historical: bool = False) -> dict:
    result = {"type": "plan", "name": plan["title"], "status": plan["status"],
              "plan_id": plan["plan_id"], "loop_no": plan["loop_no"], "revision": plan["revision"], "read_only": historical}
    if "file_name" in plan:
        result["file_name"] = plan["file_name"]
    if include_details:
        detail = {key: plan[key] for key in (
            "goal", "scope", "phase", "scene_ids", "artifact_dir", "artifact_refs", "previous_id",
            "parent_plan", "child_plan", "loop_artifact_dir", "feedback", "component_ids")}
        detail["depends_on"] = [v for v in plan["depends_on"] if isinstance(v, str) and v.startswith("plan_") and v[5:].strip()]
        detail.update({key: kst_minute(plan[key]) for key in ("created_at", "updated_at")})
        detail["steps"] = [{key: step[key] for key in ("step_id", "step_type", "name", "status")} for step in plan["steps"]]
        result["plan"] = detail
    return result


def step_detail(record: dict, include_details: bool = False, *, historical: bool = False) -> dict:
    step = record["step"]
    result = {"step_id": step["step_id"], "type": "step", "name": step["name"], "status": step["status"],
              "plan_id": record["plan_id"], "loop_no": record["loop_no"], "revision": record["revision"], "read_only": historical}
    if include_details:
        result["step"] = {key: step[key] for key in ("step_type", "input_refs", "output_refs", *STEP_HANDOFF_FIELDS)}
    return result


def project(payload: dict, groups: list[str] | None) -> dict:
    if requires_full_evidence(payload):
        return payload
    result = dict(payload)
    if "phases" in result:
        result["phases"] = [select_fields(row, groups, PHASE_CORE, PHASE_GROUPS) for row in result["phases"]]

    if "revisions" in result:
        core = {"loop_no", "revision", "operation", "step_id"}
        result["revisions"] = [select_fields(row, groups, core, REVISION_GROUPS) for row in result["revisions"]]

    return result
