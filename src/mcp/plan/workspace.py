"""Plan-owned artifact folders and their current references in the shared store."""
from datetime import datetime
import json
import ntpath
from pathlib import Path
import re

from pydantic import StrictBool, StrictInt

from almond_mcp.managed_paths import project_path, relative_path
from almond_mcp.plan.output import STEP_HANDOFF_FIELDS
from almond_mcp.plan.store import StepPrerequisiteError
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload


ARTIFACT_ROOT = ".almond/produced"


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
            self._recover_rename(db)
            plan = self._claim_folder(db, plan, artifact_name)
            number = plan["loop_no"] if resume else plan["loop_no"] + 1
            candidate = project_path(f"{plan['artifact_dir']}/{number:02d}", base=self.root)
            if not resume and candidate.exists():
                raise ValueError("The next Loop folder already exists; preserve or relocate those files before starting this Loop.")
            if resume and not number:
                raise ValueError("No Loop has been executed. Call plan_03-execute_looping tool without resume first.")
            transition_id = record_intent(number, feedback or (plan["feedback"] if resume else ""))
            return self.store._commit_loop(db, plan, resume, feedback, transition_id)

    def loop_result(self, plan):
        plan_id = plan["plan_id"]
        previous = self.store.get_plan(plan_id, loop_no=plan["loop_no"]-1)
        return {**self._selection(plan, ""), "title": plan["title"], "goal": plan["goal"], "plan_status": plan["status"],
                "feedback": plan["feedback"], "steps": plan["steps"],
                "next_step_id": next((s["step_id"] for s in plan["steps"] if s["status"] != "completed"), None),
                "previous_loop": None if previous is None else {"loop_no": previous["loop_no"], "steps": previous["steps"]},
                "policy_reminder": '같은 Plan·최신 Loop의 직전 Step을 완료한 후 다음 Step을 선택·시작·완료합니다. 기존 결과는 확인한 뒤 재사용하고 산출물은 이 회차의 artifact_dir에 작성합니다. Plan 완료는 사용자가 결정합니다.'}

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

            # A different Plan may already have consumed this pre-execution
            # folder. Its immutable past Loop paths must not be invalidated.
            for row in db.execute("""SELECT r.snapshot_json FROM generation_plan_revisions r
                JOIN generation_plans p ON p.plan_id=r.plan_id WHERE r.loop_no<p.loop_no"""):
                snapshot = json.loads(row[0])
                refs = list(snapshot.get("artifact_refs", []))
                for step in snapshot.get("steps", []):
                    refs.extend(step.get("input_refs", []))
                    refs.extend(step.get("output_refs", []))
                if any(rewrite(ref) != ref for ref in refs):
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
                        inputs, outputs = [rewrite(ref) for ref in step["input_refs"]], [rewrite(ref) for ref in step["output_refs"]]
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


def register(mcp, runtime):
    def workspace():
        if runtime is None or runtime.workspace is None:
            raise RuntimeError("The project workspace is not connected.")
        return runtime.workspace

    @public_tool(mcp, "plan_10-set_working")
    def set_working_plan(plan_id: str, step_id: str = "", artifact_name: str = "", loop_no: StrictInt | None = None) -> dict:
        try:
            return {"status": "success", **workspace().select(plan_id, step_id, artifact_name, loop_no)}
        except StepPrerequisiteError as exc:
            return error_payload(str(exc), error_code=exc.code)

    @public_tool(mcp, "plan_03-execute_looping")
    def execute_looping(plan_id: str, resume: StrictBool = False, feedback: str = "", artifact_name: str = "") -> dict:
        return {"status": "success", **workspace().execute_looping(plan_id, resume, feedback, artifact_name)}

    @public_tool(mcp, "plan_09-rename_artifact_folder")
    def rename_artifact_folder(name: str, plan_id: str = "") -> dict:
        return {"status": "success", **workspace().rename(name, plan_id)}
