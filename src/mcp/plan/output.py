"""Public planning summaries; persistence and revision snapshots remain complete."""
from datetime import datetime, timedelta, timezone
import json

from rhinobeyond.managed_paths import relative_output
from rhinobeyond.plan.updates import PlanningUpdate
from rhinobeyond.query_output import requires_full_evidence, select_fields


PHASE_CORE = {"phase_id", "name", "status", "plan_count", "depends_on", "previous_id"}
AUDIT_FIELDS = {"created_at", "updated_at"}
PHASE_GROUPS = {
    "description": {"description"},
    "scope": set(),  # Preserve existing Phase list requests after file links move to Plan.
    "audit": AUDIT_FIELDS,
}
PLAN_HANDOFF_FIELDS = ("grounding", "goal", "takeaways", "design_rationale", "feedback", "completed_summary")


def encode(payload: dict) -> str:
    """Planning handles are always visible; errors retain their original evidence."""
    value = payload if requires_full_evidence(payload) else relative_output(
        payload, verbatim_fields=PLAN_HANDOFF_FIELDS
    )
    return json.dumps(value, ensure_ascii=False)


def update_ack(update: PlanningUpdate, kind: str) -> dict:
    """Report skips separately from persisted data; never claim a no-op was applied."""
    outcome = "no_change"
    if update.changed:
        outcome = "partial_success" if update.issues else "updated"
    keys = ("phase_id", "status") if kind == "phase" else ("plan_id", "version_no", "status")
    result = {
        "status": outcome,
        "changed": update.changed,
        kind: {key: update.record[key] for key in keys},
        "issues": update.issues,
    }
    if kind == "plan" and update.plan_completed:
        result["next_step_guide"] = (
            "이 Plan에서만 사용했고 더 이상 필요 없는 객체·레이어·레이아웃·Named View를 정리하세요. "
            "산출물 경로와 기록은 plan_05-get tool로 확인하세요."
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
    result = {
        "type": "plan",
        "name": plan["title"],
        "status": plan["status"],
        "plan_id": plan["plan_id"],
        "version_no": plan["version_no"],
        "read_only": historical or bool(plan.get("read_only")),
    }
    if "file_name" in plan:
        result["file_name"] = plan["file_name"]
    if include_details:
        detail = {
            key: plan[key]
            for key in (
                "grounding",
                "goal",
                "takeaways",
                "design_rationale",
                "completed_summary",
                "input_refs",
                "output_refs",
                "artifact_refs",
                "artifact_dir",
                "plan_artifact_dir",
                "feedback",
                "phase",
                "scene_ids",
                "previous_id",
                "parent_plan",
                "child_plan",
                "component_ids",
            )
            if key in plan
        }
        detail["depends_on"] = [
            v for v in plan.get("depends_on", [])
            if isinstance(v, str) and v.startswith("plan_") and v[5:].strip()
        ]
        detail.update({key: kst_minute(plan[key]) for key in ("created_at", "updated_at")})
        result["plan"] = detail
    return result


def project(payload: dict, groups: list[str] | None) -> dict:
    if requires_full_evidence(payload):
        return payload
    result = dict(payload)
    if "phases" in result:
        result["phases"] = [select_fields(row, groups, PHASE_CORE, PHASE_GROUPS) for row in result["phases"]]

    return result
