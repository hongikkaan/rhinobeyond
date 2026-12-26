"""Pure review and run decisions. No ledger, filesystem or worker access."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, NamedTuple


SAVE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?SAVE(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
SHEETS_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?SHEETS(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
PDF_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?PDF(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
STATUS_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?STATUS(?:\*\*|`)?\s*:\s*([A-Z_]+)\s*$", re.MULTILINE)
CHECKPOINT_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*|`)?CHECKPOINT(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE
)
CLEANUP_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?CLEANUP(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
PLAN_STATUS_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*|`)?PLAN_STATUS(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE
)


class Reply(NamedTuple):
    save: str | None
    sheets: str | None
    pdf: str | None
    status: str | None
    cleanup: str | None
    plan_status: str | None
    checkpoint: str | None
    lines: list[str]


def parse_reply(output: str) -> Reply:
    def value(pattern):
        match = pattern.search(output)
        return match.group(1).strip() if match else None

    return Reply(value(SAVE_RE), value(SHEETS_RE), value(PDF_RE), value(STATUS_LINE_RE),
                 value(CLEANUP_RE), value(PLAN_STATUS_RE), value(CHECKPOINT_RE),
                 [line.strip() for line in output.splitlines() if line.strip()])


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def protected_plan(snapshot: dict[str, Any], next_draft: bool) -> str:
    # Only the current unsubmitted version's proposal fields may change in PLAN_ONLY.
    if next_draft:
        return digest(snapshot)
    current = {k: v for k, v in snapshot["current"].items() if k not in ("grounding", "goal", "input_refs")}
    return digest(snapshot | {"current": current})


def proposal(snapshot: dict[str, Any] | None, b: dict[str, Any], reply: Reply) -> dict[str, Any] | None:
    """Never open the next working version just to write or revise its proposal."""
    if not snapshot or not b.get("run_id"):
        return None
    if protected_plan(snapshot, b["next_draft"]) != b.get("source_digest"):
        return None
    current = snapshot["current"]
    if current["plan_id"] != b["plan_id"] or current["version_no"] != b["version_no"]:
        return None
    lines = reply.lines
    markers = [line for line in lines if line.startswith("PLAN_READY:")]
    if markers != [f"PLAN_READY: {b['run_id']}"]:
        return None
    drafts = [line.removeprefix("NEXT_PLAN:").strip() for line in lines if line.startswith("NEXT_PLAN:")]
    summary = "\n".join(line for line in lines if not line.startswith(("PLAN_READY:", "NEXT_PLAN:")))
    if not summary or bool(drafts) != b["next_draft"]:
        return None
    target = current
    if drafts:
        if len(drafts) != 1:
            return None
        try:
            draft = json.loads(drafts[0])
        except json.JSONDecodeError:
            return None
        if not isinstance(draft, dict) or not isinstance(draft.get("feedback"), str):
            return None
        target = {k: draft.get(k) for k in ("grounding", "goal", "input_refs")}
        target.update(plan_id=b["plan_id"], version_no=b["version_no"] + 1, previous_feedback=draft["feedback"])
    refs = target.get("input_refs")
    if (not isinstance(refs, list) or not refs or any(not isinstance(r, str) or not r.strip() for r in refs)
            or not all(isinstance(target.get(k), str) and target[k].strip() for k in ("grounding", "goal"))):
        return None
    return {"plan": target, "source": snapshot if drafts else snapshot.get("previous"), "worker_reply": summary}


def checkpoint_payload(snapshot: dict | None, b: dict, reply: Reply) -> dict | None:
    if not snapshot or not b.get("run_id"):
        return None
    if reply.status != "CHECKPOINT" or (reply.save or "").upper() != "OK":
        return None
    if reply.sheets is not None or reply.pdf is not None:
        return None
    cp_summary = reply.checkpoint
    body_lines = [line for line in reply.lines if not STATUS_LINE_RE.match(line) and not SAVE_RE.match(line)]
    worker_reply = "\n".join(body_lines).strip()
    if not worker_reply:
        return None
    current = snapshot["current"]
    return {
        "plan_id": current["plan_id"],
        "version_no": current["version_no"],
        "db_status": current["status"],
        "save": "OK",
        "summary": cp_summary or body_lines[0],
        "worker_reply": worker_reply,
    }


def approved_version(b: dict) -> int | None:
    """A checkpoint records the observed version, not whether the draft was opened."""
    current = b.get("version_no")
    if type(current) is not int or current < 1:
        return None
    approved = b.get("approved_proposal_plan")
    if approved is None:
        # Older current-round runs need no draft. A pending draft without its
        # original target cannot distinguish a pre-open from a post-open pause.
        return current if b.get("next_draft") is False else None
    if not isinstance(approved, dict) or not b.get("plan_id") or approved.get("plan_id") != b["plan_id"]:
        return None
    target = approved.get("version_no")
    if type(target) is int and (target == current or (b.get("next_draft") is True and target == current + 1)):
        return target
    return None


def checkpoint_matches(b: dict, checkpoint: dict) -> bool:
    return (checkpoint["plan_id"] == b.get("plan_id")
            and checkpoint["version_no"] == b.get("version_no")
            and approved_version(b) is not None)


def needs_next_version(b: dict, version: int, *, resume: bool, plan_changed: bool, submitted: bool) -> bool:
    if resume:
        # Only called after checkpoint_matches. Existing outputs are not new approvals.
        return approved_version(b) == version + 1
    reviewed_submission = b.get("next_draft") and b.get("expected_action") == "plan"
    return bool(submitted or (not plan_changed and b.get("version_no") == version
                              and (b.get("status") == "SUBMITTED" or reviewed_submission)))


def checkpoint_errors(b: dict, reply: Reply, version: int, checkpoint: dict | None) -> list[str]:
    errors = []
    if not reply.save:
        errors.append("MISSING_MANIFEST_SAVE_LINE")
    elif reply.save.upper() != "OK":
        errors.append(f"SAVE_NOT_OK: {reply.save}")
    if reply.sheets is not None or reply.pdf is not None:
        errors.append("CHECKPOINT_MUST_NOT_INCLUDE_FINAL_SHEETS_OR_PDF_MANIFEST")
    target = approved_version(b)
    if (target is None or version not in (b.get("version_no"), target)
            or (checkpoint and (checkpoint["version_no"] != version or checkpoint["plan_id"] != b.get("plan_id")))):
        errors.append("UNREVIEWED_VERSION")
    if not checkpoint:
        errors.append("INVALID_CHECKPOINT_RESPONSE")
    return errors


def chores_complete(reply: Reply, run_id: str | None) -> bool:
    return bool(run_id and reply.pdf is None and reply.sheets is None and reply.save == "OK"
                and f"CHORES_DONE: {run_id}" in reply.lines
                and any(not line.startswith(("SAVE:", "CHORES_DONE:")) for line in reply.lines))


def decide_result(action: str, reply: Reply, *, exit_code: int, run_id: str | None,
                  db_status: str | None, proposal: dict | None, pdf_exists: bool,
                  discrepancies: list[str]) -> tuple[str, list[str]]:
    """Keep legacy work acceptance and diagnostics distinct from current submissions."""
    if exit_code != 0:
        return "FAILED", [*discrepancies, f"NON_ZERO_EXIT_CODE: {exit_code}"]
    if reply.status in ("BLOCKED_USER", "NEEDS_PLAN"):
        return reply.status, discrepancies
    if action == "plan":
        if not proposal or any(x is not None for x in (reply.pdf, reply.sheets, reply.save)):
            return "FAILED", [*discrepancies, "EXPECTED_PLAN_ONLY_RESPONSE_WITH_GROUNDING_GOAL_AND_INPUT_REFS"]
        return "PLAN_REVIEW", discrepancies
    if action == "execute" and reply.status == "CHECKPOINT":
        return ("FAILED" if discrepancies else "CHECKPOINT_REVIEW"), discrepancies
    if action == "chores" and chores_complete(reply, run_id):
        return "CHORES_DONE", discrepancies
    if action == "complete":
        if db_status == "completed" and (not run_id or (
                reply.save == "OK" and reply.cleanup and reply.plan_status == "completed")):
            return "DONE", discrepancies
        return "FAILED", [*discrepancies, f"CHECK_COMPLETE_CLEANUP_AND_DB_STATUS: {db_status!r}"]
    if action == "work":
        accepted = pdf_exists and (reply.save or "").upper().startswith("OK")
    else:
        accepted = action in ("execute", "chores") and not discrepancies
    return ("SUBMITTED" if accepted else "FAILED"), discrepancies
