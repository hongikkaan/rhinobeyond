"""Plan-owned artifact folders and their current references in the shared store."""
from datetime import datetime
import json
import ntpath
from pathlib import Path
import re
import sqlite3

from pydantic import StrictBool

from almond_mcp.managed_paths import project_path, relative_path
from almond_mcp.plan.completion import TEMP_CLEANUP_FAILED, update_step
from almond_mcp.plan.output import STEP_HANDOFF_FIELDS
from almond_mcp.plan.requests import UpdateStep
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload


ARTIFACT_ROOT = ".almond/produced"
CHECK_WORK = "Do not repeat plan_11-next_step tool. Check context_04-get_project_info tool and plan_05-get tool first."
CLEANUP_GUIDE = (
    "Do not repeat plan_11-next_step tool. Check the Step with plan_05-get tool and inspect Rhino's Temp tree "
    "with context_04-get_project_info tool (option=['layer_tree']), or directly in Rhino if the tool is blocked. "
    "Resolve the cleanup before changing connections."
)


def overlapping_step_error():
    return {**error_payload("A Step transition is already in progress on this connection. This call changed nothing.",
                            error_code="step_transition_in_progress"),
            "next_step_guide": f"Wait for the first call's result. {CHECK_WORK}"}


def selection_unconfirmed(plan, step):
    return {**error_payload("The Step was saved as completed and Temp cleanup was confirmed, "
                            "but the work selection transition could not be confirmed.",
                            error_code="step_selection_unconfirmed"),
            "plan": plan, "step": step, "changed": True, "cleanup_state": "confirmed",
            "requires_reconciliation": True,
            "next_step_guide": (
                f"{CHECK_WORK} Do not repeat Temp cleanup. In plan_05-get tool, query this plan_id and loop_no "
                "with target=plan and include_details=true; use plan.loop_artifact_dir for this Loop's output. "
                "If selection was not recovered, check the Rhino model and Plan records. Only if this Loop is "
                "still current and has unfinished Steps, resume on a new connection with "
                "plan_03-execute_looping tool (resume=true). Do not start a new Loop or complete the Plan automatically.")}


def _cleanup_error_guide(latest, loop_no):
    if not latest or latest["loop_no"] != loop_no or _first_open(latest) is None:
        return f"{CLEANUP_GUIDE} Do not start a new Loop or complete the Plan automatically."
    return (f"{CLEANUP_GUIDE} Only after resolving the cleanup, resume on a new connection "
            "with plan_03-execute_looping tool (resume=true).")


def _first_open(plan):
    return next((s for s in plan["steps"] if s["status"] != "completed"), None)


def folder_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("artifact_name must be a nonempty folder name.")
    name = name.strip()
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((".", " ")) or name in {".", ".."}:
        raise ValueError("artifact_name must be one Windows folder name, not a path.")
    # All runtime hosts are local Windows processes using the user's local date.
    return name if re.match(r"^\d{6}_", name) else datetime.now().strftime("%y%m%d_") + name


class PlanArtifacts:
    """Shared Plan operations. The runtime supplies atomic recovery-file I/O."""

    def __init__(self, store, root, rename_path, read_json, write_json):
        self.store = store
        self.root = root
        self.rename_path = rename_path
        self.read_json = read_json
        self.write_json = write_json

    def recover(self) -> None:
        """Reconcile interrupted filesystem moves with committed DB ownership.

        Runtime callers hold the project StoreGate throughout recovery and use.
        SQLite's write transaction also prevents recovery racing a live rename.
        """
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._recover_rename(db)

    def _recover_rename(self, db):
        try:
            intent = self.read_json(self.rename_path)
        except FileNotFoundError:
            return
        if intent.get("schema") != "almond-workspace-rename":
            raise ValueError("Invalid workspace rename recovery record.")
        plan = self.store._read_generation_plan(db, intent["plan_id"])
        original, destination = intent["original"], intent["destination"]
        source = project_path(original, base=self.root)
        target = self.artifact_root(destination)
        if source.parent not in {project_path(p, base=self.root) for p in (ARTIFACT_ROOT, "tmp", ".almond/tmp")}:
            raise ValueError("Invalid workspace rename recovery source.")
        if plan is None or plan["artifact_dir"] not in (original, destination):
            raise ValueError("Workspace rename recovery conflicts with current Plan ownership.")
        if intent["source_existed"]:
            expected, other = (source, target) if plan["artifact_dir"] == original else (target, source)
            if expected.exists() == other.exists():
                raise ValueError("Workspace rename recovery requires exactly one owned folder; preserve both paths for review.")
            if other.exists():
                expected.parent.mkdir(parents=True, exist_ok=True)
                other.rename(expected)
        self.rename_path.unlink()

    def artifact_root(self, value: str) -> Path:
        target = project_path(value, base=self.root)
        if target.parent != project_path(ARTIFACT_ROOT, base=self.root):
            raise ValueError("Plan artifacts must be under .almond/produced. "
                             "Use plan_09-rename_artifact_folder tool with this Plan ID to migrate its legacy folder.")
        return target

    def _claim_folder(self, db, plan, artifact_name):
        plan_id = plan["plan_id"]
        directory = plan["artifact_dir"]
        if not directory:
            label = artifact_name or re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', plan["goal"])[:60].strip('. ') or "work"
            directory = ARTIFACT_ROOT + "/" + folder_name(label)
            existing = db.execute("SELECT 1 FROM generation_plans WHERE artifact_dir = ? COLLATE NOCASE", (directory,)).fetchone()
            if existing or project_path(directory, base=self.root).exists():
                if artifact_name:
                    raise ValueError("That artifact folder is already in use; choose another name.")
                directory += "_" + plan_id.removeprefix("plan_")
            if project_path(directory, base=self.root).exists():
                raise ValueError("The artifact folder already exists and is not owned by this Plan.")
            db.execute("UPDATE generation_plans SET artifact_dir = ? WHERE plan_id = ?", (directory, plan_id))
            plan = self.store._record_generation_revision(db, plan_id, "set_artifact_dir")
        else:
            self.artifact_root(directory)
            if artifact_name and directory != ARTIFACT_ROOT + "/" + folder_name(artifact_name):
                raise ValueError("This Plan already owns an artifact folder. Use plan_09-rename_artifact_folder tool to rename it.")
        return plan

    @staticmethod
    def _selection(plan, step_id):
        return {"plan_id": plan["plan_id"], "step_id": step_id, "loop_no": plan["loop_no"],
                "plan_artifact_dir": plan["artifact_dir"], "artifact_dir": plan["loop_artifact_dir"],
                "revision": plan["revision"]}

    def select(self, plan_id, step_id, artifact_name, loop_no):
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # Refusing the Step cannot reconcile folders or change a connection.
            plan, previous = self.store._selection_target(db, plan_id, step_id, loop_no)
            self._recover_rename(db)
            plan = self._claim_folder(db, plan, artifact_name)
        result = self._selection(plan, step_id)
        if previous is not None:
            notes = {key: previous[key] for key in STEP_HANDOFF_FIELDS if previous[key]}
            if notes:
                result["previous_step"] = notes
        return result

    def start_loop(self, plan_id, resume, feedback, artifact_name, record_intent):
        # A folder claim, Loop and its recovery receipt succeed or fail together.
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            plan, _ = self.store._selection_target(db, plan_id, "", None)
            original_revision = plan["revision"]
            self._recover_rename(db)
            plan = self._claim_folder(db, plan, artifact_name)
            number = plan["loop_no"] if resume else plan["loop_no"] + 1
            candidate = project_path(f"{plan['artifact_dir']}/{number:02d}", base=self.root)
            if not resume and candidate.exists():
                raise ValueError("The next Loop folder already exists; preserve or relocate those files before starting this Loop.")
            if resume and not number:
                raise ValueError("No Loop has been executed. Call plan_03-execute_looping tool without resume first.")
            plan = self.store._execute_looping(db, plan, resume, feedback)
            selected = _first_open(plan)
            plan = self.store._start_step(db, plan, selected)
            step_id = selected["step_id"] if selected else None
            if resume and step_id is None and plan["revision"] == original_revision:
                # The finished Loop was only inspected; there is no transition to recover.
                return plan, step_id, None
            transition_id = record_intent(plan, step_id)
            self.store._save_transition(db, plan, transition_id)
            return plan, step_id, transition_id

    def loop_result(self, plan):
        plan_id = plan["plan_id"]
        previous = self.store.get_plan(plan_id, loop_no=plan["loop_no"]-1)
        selected = _first_open(plan)
        step_id = selected["step_id"] if selected else ""
        return {**self._selection(plan, step_id), "title": plan["title"], "goal": plan["goal"], "plan_status": plan["status"],
                "feedback": plan["feedback"], "steps": plan["steps"],
                "current_step": selected, "next_step_id": step_id or None,
                "previous_loop": None if previous is None else {"loop_no": previous["loop_no"], "steps": previous["steps"]},
                "next_step_guide": ("Use context_01-get_policy tool if the task needs a framework or workflow. After verifying the Step, call plan_11-next_step tool."
                                    if selected else "No unfinished Step in the latest Loop. The artifact_dir contains its results.")}

    def advance(self, work, send, record_intent):
        plan = self.store.get_plan(work["plan_id"])
        step_id, loop_no = work["step_id"], work["loop_no"]
        self.store._check_current_loop(plan, loop_no)
        step = next((s for s in plan["steps"] if s["step_id"] == step_id), None)
        if step is None or step["status"] != "running":
            guide = ("Do not repeat plan_11-next_step tool or Temp cleanup. Check the latest Plan and Steps "
                     "with plan_05-get tool, and inspect the Rhino model and Temp with "
                     "context_04-get_project_info tool or directly in Rhino.")
            if _first_open(plan) is not None:
                guide += (" Only after resolving any uncertainty and confirming unfinished Steps remain in this Loop, "
                          "reconnect and call plan_03-execute_looping tool with resume=true.")
            else:
                guide += " If the Loop is finished, use the existing results. Do not start a new Loop."
            return {**error_payload("The selected Step is no longer running. This connection cannot advance it. "
                                    "Nothing was changed.", error_code="step_not_running"),
                    "next_step_guide": guide}, None
        earlier = _first_open(plan)
        if earlier is not None and earlier["step_id"] != step_id:
            return {**error_payload(f"Earlier Step {earlier['step_id']} is {earlier['status']} in Loop {loop_no}. "
                                    "The current Step was not completed.", error_code="step_predecessor_incomplete"),
                    "changed": False, "cleanup_state": "not_started",
                    "next_step_guide": "Check this Loop's Steps with plan_05-get tool and resolve the earlier Step before advancing."}, None
        # Preserve native post-commit cleanup and stop if it cannot be verified.
        request = UpdateStep(target="step", plan_id=plan["plan_id"], step_id=step_id, status="completed",
                             loop_no=loop_no, expected_revision=plan["revision"])
        result = update_step(self.store, request, send)
        if result.get("status") == "error":
            guide = CHECK_WORK
            if result.get("error_code") == TEMP_CLEANUP_FAILED:
                try:
                    latest = self.store.get_plan(work["plan_id"])
                except (OSError, sqlite3.Error):
                    latest = None  # Preserve the cleanup receipt even if the Plan cannot be re-read.
                guide = _cleanup_error_guide(latest, loop_no)
            return {**result, "next_step_guide": guide}, None

        try:
            snapshot, next_id = self._commit_advance(result["plan"], record_intent)
        except (OSError, RuntimeError, ValueError, KeyError, sqlite3.Error):
            return selection_unconfirmed(result["plan"], result["step"]), None
        completed = next(s for s in snapshot["steps"] if s["step_id"] == step_id)
        running = next((s for s in snapshot["steps"] if s["step_id"] == next_id), None)
        value = {**self._selection(snapshot, next_id or ""), "status": "executed", "completed_step": completed,
                 "current_step": running, "loop_finished": running is None}
        if running:
            value["next_step_guide"] = "Use context_01-get_policy tool if the task needs a framework or workflow."
        else:
            value["next_step_guide"] = (
                "Report the actual results once and stop. If there are drawings, use artifact_dir to find them. "
                "Read context_01-get_policy tool with workflow=feedback_reporting. "
                "Only after user confirmation, use plan_12-update tool with this loop_no to record completion separately.")
        return value, (snapshot, next_id)

    def _commit_advance(self, plan, record_intent):
        # Reject concurrent edits after cleanup; inspect all Steps before closing.
        plan_id = plan["plan_id"]
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            snapshot = self.store._read_generation_plan(db, plan_id)
            self.store._check_step_update_plan(snapshot, plan_id, plan["revision"], plan["loop_no"])
            following = _first_open(snapshot)
            snapshot = self.store._start_step(db, snapshot, following)
            next_id = following["step_id"] if following else None
            self.store._save_transition(db, snapshot, record_intent(snapshot, next_id))
        return snapshot, next_id

    def rename(self, name: str, plan_id: str) -> dict:
        self.recover()
        destination = ARTIFACT_ROOT + "/" + folder_name(name)
        with self.store._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            plan = self.store._read_generation_plan(db, plan_id)
            if not plan or not plan["artifact_dir"]:
                raise ValueError("Select an existing Plan artifact folder before renaming it.")
            original = plan["artifact_dir"]
            source, target = project_path(original, base=self.root), project_path(destination, base=self.root)
            if source == target:
                return {"artifact_dir": original}
            if plan["loop_no"] > 0:
                raise ValueError("Cannot rename a Plan folder after plan_03-execute_looping tool; earlier Loop file paths must remain unchanged.")
            if target.exists() or db.execute("SELECT 1 FROM generation_plans WHERE artifact_dir = ? COLLATE NOCASE", (destination,)).fetchone():
                raise ValueError("The target artifact folder already exists or belongs to another Plan.")
            allowed_roots = {project_path(relative, base=self.root)
                             for relative in (ARTIFACT_ROOT, "tmp", ".almond/tmp")}
            if source.parent not in allowed_roots:
                raise ValueError("Only a directly owned Plan artifact folder can be renamed.")

            def rewrite(ref):
                # URI/opaque references are not filesystem paths. A Windows
                # absolute drive path is the exception to the scheme prefix.
                if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", ref) and not re.match(r"^[A-Za-z]:[/\\]", ref):
                    return ref
                value = ntpath.normpath(relative_path(ref, str(self.root))).replace("\\", "/")
                prefix = ntpath.normpath(original).replace("\\", "/")
                key, prefix_key = ntpath.normcase(value), ntpath.normcase(prefix)
                matches = key == prefix_key or key.startswith(prefix_key + "\\")
                return destination + value[len(prefix):] if matches else ref

            def rewrite_step_ref(ref):
                kind, marker, value = ref.partition(":")
                if not marker or re.match(r"^[A-Za-z]:[/\\]", ref):
                    return rewrite(ref)  # Untyped legacy file reference.
                if kind.strip().casefold() not in {"file", "파일"}:
                    return ref  # Layout, Named View, URL or other typed/opaque reference.
                path = value.lstrip()
                return kind + marker + value[:len(value) - len(path)] + rewrite(path) if path else ref

            # A different Plan may already have consumed this pre-execution
            # folder. Its immutable past Loop paths must not be invalidated.
            for row in db.execute("""SELECT r.snapshot_json FROM generation_plan_revisions r
                JOIN generation_plans p ON p.plan_id=r.plan_id WHERE r.loop_no<p.loop_no"""):
                snapshot = json.loads(row[0])
                refs = snapshot.get("artifact_refs", [])
                step_refs = []
                for step in snapshot.get("steps", []):
                    step_refs.extend(step.get("input_refs", []))
                    step_refs.extend(step.get("output_refs", []))
                if any(rewrite(ref) != ref for ref in refs) or any(rewrite_step_ref(ref) != ref for ref in step_refs):
                    raise ValueError("Cannot rename a folder referenced by a past Loop; its file paths must remain unchanged.")

            try:
                self.write_json(self.rename_path, {"schema": "almond-workspace-rename", "plan_id": plan_id,
                    "original": original, "destination": destination, "source_existed": source.exists()})
                if source.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source.rename(target)
                for row in db.execute("SELECT plan_id FROM generation_plans").fetchall():
                    current = self.store._read_generation_plan(db, row["plan_id"])
                    refs = [rewrite(ref) for ref in current["artifact_refs"]]
                    changed = current["plan_id"] == plan_id or refs != current["artifact_refs"]
                    db.execute("UPDATE generation_plans SET artifact_refs_json = ?, artifact_dir = ? WHERE plan_id = ?",
                               (json.dumps(refs), destination if current["plan_id"] == plan_id else current["artifact_dir"], current["plan_id"]))
                    for step in current["steps"]:
                        inputs = [rewrite_step_ref(ref) for ref in step["input_refs"]]
                        outputs = [rewrite_step_ref(ref) for ref in step["output_refs"]]
                        if (inputs, outputs) != (step["input_refs"], step["output_refs"]):
                            changed = True
                            db.execute("UPDATE generation_loop_steps SET input_refs_json = ?, output_refs_json = ? WHERE plan_id = ? AND loop_no = ? AND step_id = ?",
                                       (json.dumps(inputs), json.dumps(outputs), current["plan_id"], current["loop_no"], step["step_id"]))
                    if changed:
                        self.store._record_generation_revision(db, current["plan_id"], "rename_artifact_folder")
                db.commit()
            except BaseException:
                db.rollback()
                self.recover()
                raise
        self.rename_path.unlink(missing_ok=True)
        return {"artifact_dir": destination, "previous_artifact_dir": original}


def register(mcp, runtime, send):
    def workspace():
        if runtime is None or runtime.workspace is None:
            raise RuntimeError("The project workspace is not connected.")
        return runtime.workspace

    @public_tool(mcp, "plan_03-execute_looping")
    def execute_looping(plan_id: str, resume: StrictBool = False, feedback: str = "", artifact_name: str = "") -> dict:
        return workspace().execute_looping(plan_id, resume, feedback, artifact_name)

    @public_tool(mcp, "plan_11-next_step")
    def next_step() -> dict:
        return workspace().next_step(send)

    @public_tool(mcp, "plan_09-rename_artifact_folder")
    def rename_artifact_folder(name: str, plan_id: str = "") -> dict:
        return {"status": "success", **workspace().rename(name, plan_id)}
