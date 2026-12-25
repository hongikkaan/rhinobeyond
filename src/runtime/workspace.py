"""Publish each document connection's selection after the shared Plan commits."""
from enum import Enum, auto
from pathlib import Path
import re
from uuid import uuid4

from almond_mcp.managed_paths import project_path
from almond_mcp.plan.workspace import CHECK_WORK, PlanArtifacts, selection_unconfirmed
from almond_mcp.tool_response import error_payload
from project import read_json, write_json


def _active_loop_error(plan_id):
    return {**error_payload("A Plan is already looping on this connection.", error_code="loop_already_active"),
            "plan_id": plan_id}


class _ReceiptUse(Enum):
    CURRENT = auto()
    HISTORY = auto()
    STALE = auto()


def _stale_start_error(plan, use):
    history_guide = ""
    if use is _ReceiptUse.HISTORY:
        history_guide = (f"To find the earlier artifact path, use plan_05-get tool with "
                         f"loop_no={plan['loop_no']} and include_details=true. ")
    return {**error_payload("The saved Loop start no longer matches the current work. No Loop was started.",
                            error_code="stale_loop"), "plan_id": plan["plan_id"],
            "next_step_guide": (history_guide + "Check the latest Plan and Steps with plan_05-get tool. Resolve any "
                                "uncertain Rhino changes or Temp cleanup first. If work remains, reconnect and "
                                "explicitly call plan_03-execute_looping tool with resume=true.")}


class Workspace:
    def __init__(self, locations: dict, store):
        self.locations, self.store = locations, store
        self.root = Path(locations["project_dir"])
        self.state_path = Path(locations["session_dir"]) / "work.json"
        self.artifacts = PlanArtifacts(store, self.root, Path(locations["storage"]) / "workspace-rename.json",
                                       read_json, write_json)
        self.loop_path = self.state_path.with_name("workspace-loop.json")
        self._finished_loop = None
        self._confirmation_revision = None

    def _read_loop(self):
        try:
            intent = read_json(self.loop_path)
        except FileNotFoundError:
            return None
        if (intent.get("schema") != "almond-workspace-loop"
                or not isinstance(intent.get("transition_id"), str)
                or not re.fullmatch(r"[0-9a-f]{32}", intent["transition_id"])):
            raise ValueError("Invalid workspace Loop recovery record.")
        plan = self.store.get_loop_transition(intent["transition_id"])
        if plan and (plan["plan_id"] != intent["plan_id"] or plan["loop_no"] != intent["loop_no"]):
            raise ValueError("Workspace Loop receipt does not match its intent.")
        return intent, plan

    def _receipt_use(self, intent, plan):
        latest = self.store.get_plan(plan["plan_id"])
        if latest is None:
            return _ReceiptUse.STALE
        if latest["loop_no"] != plan["loop_no"]:
            return _ReceiptUse.STALE if intent.get("advance") else _ReceiptUse.HISTORY
        if not self._same_revision(plan, latest):
            return _ReceiptUse.STALE
        if not intent.get("advance"):
            # Recovery must still name the first unfinished, running Step (or no Step).
            step = next((s for s in latest["steps"] if s["status"] != "completed"), None)
            if step is None and intent.get("step_id") is not None:
                return _ReceiptUse.STALE
            if step is not None and (step["step_id"] != intent.get("step_id") or step["status"] != "running"):
                return _ReceiptUse.STALE
        return _ReceiptUse.CURRENT

    def _recover_loop(self):
        pending = self._read_loop()
        if pending is None:
            return None
        intent, plan = pending
        if plan is None:
            self.loop_path.unlink(missing_ok=True)
            return None
        use = self._receipt_use(intent, plan)
        if use is _ReceiptUse.CURRENT:
            self._publish(plan, intent.get("step_id", ""))
        # Keep invalid start receipts so a query cannot turn a retry into a new Loop.
        if use is _ReceiptUse.CURRENT or intent.get("advance"):
            self.loop_path.unlink(missing_ok=True)
        return intent, plan, use

    def _read_state(self):
        try:
            return read_json(self.state_path)
        except FileNotFoundError:
            return {}

    def current(self) -> dict:
        self.artifacts.recover()
        self._recover_loop()
        state = self._read_state()
        if not state.get("plan_id"):
            return {"plan_id": "", "step_id": "", "artifact_dir": ""}
        plan = self.store.get_plan(state["plan_id"])
        if plan is None:
            raise ValueError("The selected Plan no longer exists.")
        selected = state.get("loop_no", 0)
        current = plan["loop_no"]
        if selected != current:
            plan = self.store.get_plan(state["plan_id"], loop_no=selected)
            if plan is None:
                raise ValueError("The selected Loop no longer exists; reconnect and resume the current Loop.")
        return {"plan_id": state["plan_id"], "step_id": state.get("step_id", ""),
                "loop_no": selected, "read_only": selected != current,
                "plan_artifact_dir": plan["artifact_dir"], "artifact_dir": plan["loop_artifact_dir"]}

    def step_selection(self) -> dict[str, object]:
        """Resolve the selection for the completion guard without publishing it."""
        pending = self._read_loop()
        if pending and pending[1] is not None:
            intent, plan = pending
            if self._receipt_use(intent, plan) is _ReceiptUse.CURRENT:
                return intent if intent.get("step_id") else {}
        return self._read_state()

    def artifact_path(self, work=None) -> Path:
        work = self.current() if work is None else work
        if work.get("read_only"):
            raise ValueError("The selected Loop is read-only. Reconnect and resume the current Loop before writing artifacts.")
        value = work["artifact_dir"]
        if not value:
            raise ValueError("Start a Loop with plan_03-execute_looping tool before writing artifacts.")
        self.artifacts.artifact_root(work["plan_artifact_dir"])
        return project_path(value, base=self.root)

    def script_output(self, work):
        """Keep final output separate from the public active selection."""
        if work["plan_id"]:
            if work["read_only"] or not work["step_id"]:
                return work
            plan = self.store.get_plan(work["plan_id"])
            if plan and any(step["step_id"] == work["step_id"] and step["status"] == "running"
                            for step in plan["steps"]):
                return work
            return {**work, "artifact_dir": ""}

        plan = self._final_output_plan()
        if plan is None:
            return work

        output = {**work, "plan_artifact_dir": plan["artifact_dir"], "artifact_dir": plan["loop_artifact_dir"]}
        directory = self.artifact_path(output)
        # Leave creation to the existing script output path under the writer fence.
        root = self.root.resolve()
        for part in (directory, *directory.parents):
            if part == root:
                break
            if part.exists() and not part.is_dir():
                raise ValueError("A component of the managed Loop output path is not a directory.")
        return output

    def _final_output_plan(self):
        if self._confirmation_revision is None or self._finished_loop is None:
            return None
        if not self._kept_finish(self._finished_loop):
            return None
        return self.store.approved_loop_output(*self._finished_loop, confirmation_revision=self._confirmation_revision)

    def _kept_finish(self, finished):
        _, loop_no, _, step_id = finished
        state = self._read_state()
        if (state.get("plan_id"), state.get("loop_no"), state.get("step_id")) != (None, loop_no, step_id):
            self._finished_loop = None
            self._confirmation_revision = None
            return False
        return True

    def confirm_loop_output(self, update):
        """Remember approval of this connection's exact finished revision."""
        plan = update.record
        finished = self._finished_loop
        if finished is None or finished[:2] != (plan["plan_id"], plan["loop_no"]):
            return False
        if self._confirmation_revision is not None or not self._kept_finish(finished):
            return False
        revision = plan["revision"]
        expected = finished[2] + 1 if update.plan_completed else finished[2]
        if revision != expected:
            return False
        if self.store.approved_loop_output(*finished, confirmation_revision=revision) is None:
            return False
        self._confirmation_revision = revision
        return True

    def select(self, plan_id: str, step_id: str = "", artifact_name: str = "", loop_no: int | None = None) -> dict:
        pending = self._read_loop()
        result = self.artifacts.select(plan_id, step_id, artifact_name, loop_no)
        if pending:
            self._recover_loop()
        self._publish(result, step_id)
        if pending:
            self.loop_path.unlink(missing_ok=True)
        return result

    def _publish(self, plan, step_id):
        self._finished_loop = None
        self._confirmation_revision = None
        if step_id is None:
            # plan_id alone marks active work; retain the last Step and Loop.
            state = self._read_state()
            if "plan_id" not in state:
                return
            del state["plan_id"]
        else:
            state = {"plan_id": plan["plan_id"], "step_id": step_id, "loop_no": plan["loop_no"]}
        write_json(self.state_path, state)

    def _record_intent(self, plan, step_id, **fields):
        transition_id = uuid4().hex
        write_json(self.loop_path, {"schema": "almond-workspace-loop", "transition_id": transition_id,
                   "plan_id": plan["plan_id"], "loop_no": plan["loop_no"], "step_id": step_id, **fields})
        return transition_id

    @staticmethod
    def _same_revision(plan, latest):
        return latest is not None and (latest["loop_no"], latest["revision"]) == (plan["loop_no"], plan["revision"])

    def _publish_advance(self, plan, step_id):
        # Under StoreGate, publish only the exact current revision, not a superseded receipt.
        if not self._same_revision(plan, self.store.get_plan(plan["plan_id"])):
            return False
        self._publish(plan, step_id)
        return True

    def execute_looping(self, plan_id: str, resume: bool = False, feedback: str = "", artifact_name: str = "") -> dict:
        if type(resume) is not bool or not isinstance(feedback, str):
            raise ValueError("resume must be boolean and feedback must be text.")
        active = self._read_state().get("plan_id")
        if active:
            return _active_loop_error(active)

        recovered = self._recover_loop()
        if recovered:
            intent, plan, use = recovered
            if use is not _ReceiptUse.CURRENT and not intent.get("advance"):
                return _stale_start_error(plan, use)
            if not intent.get("advance") and (plan_id, resume, feedback, artifact_name) == (
                    intent["plan_id"], intent["resume"], intent["requested_feedback"], intent["artifact_name"]):
                result = self.artifacts.loop_result(plan)
                return {"status": "executed", **result}

        active = self._read_state().get("plan_id")
        if active:
            return _active_loop_error(active)

        def record_intent(plan, step_id):
            return self._record_intent(plan, step_id, resume=resume, requested_feedback=feedback,
                                       artifact_name=artifact_name)

        plan, step_id, transition = self.artifacts.start_loop(plan_id, resume, feedback, artifact_name, record_intent)
        same_finish = self._finished_loop is not None and (
            *self._finished_loop[:2], self._confirmation_revision or self._finished_loop[2]
        ) == (plan["plan_id"], plan["loop_no"], plan["revision"])
        if transition is not None or not same_finish:
            # A no-op check may retain evidence, but only normal Step completion creates it.
            self._publish(plan, step_id)
        result = self.artifacts.loop_result(plan)
        self.loop_path.unlink(missing_ok=True)
        return {"status": "executed", **result}

    def next_step(self, send):
        try:
            pending = self._recover_loop()
            if pending:
                intent, plan, use = pending
                if use is not _ReceiptUse.CURRENT and not intent.get("advance"):
                    return _stale_start_error(plan, use)
                return {**error_payload("Checked a prior work selection transition. No Step was advanced.",
                                        error_code="step_transition_unconfirmed"),
                        "requires_reconciliation": True, "next_step_guide": CHECK_WORK}
            work = self.current()
            if not work["plan_id"]:
                return error_payload("No active Loop on this connection.", error_code="no_active_loop")
            if work["read_only"]:
                return error_payload(f"The selected Loop is read-only. {CHECK_WORK}", error_code="stale_loop")
            result, selection = self.artifacts.advance(
                work, send, lambda plan, step: self._record_intent(plan, step, advance=True))
            if selection is None:
                return result
            plan, step_id = selection
            try:
                published = self._publish_advance(plan, step_id)
                self.loop_path.unlink(missing_ok=True)
            except Exception:
                published = False
            if not published:
                # Keep the completed record and verified cleanup distinct from selection I/O.
                return selection_unconfirmed(
                    {"plan_id": plan["plan_id"], "loop_no": plan["loop_no"], "revision": plan["revision"], "status": plan["status"]},
                    {"step_id": result["completed_step"]["step_id"], "status": "completed"},
                )
            if step_id is None:
                # Only this successful transition authenticates the connection's final output.
                self._finished_loop = (plan["plan_id"], plan["loop_no"], plan["revision"],
                                       result["completed_step"]["step_id"])
            return result
        except Exception as exc:
            return {**error_payload(str(exc), error_code="step_transition_unconfirmed"),
                    "requires_reconciliation": True, "next_step_guide": CHECK_WORK}

    def rename(self, name: str, plan_id: str = "") -> dict:
        return self.artifacts.rename(name, plan_id or self.current()["plan_id"])
