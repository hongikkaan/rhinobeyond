"""Publish each document connection's working Plan version after the shared Plan commits."""
from pathlib import Path

from rhinobeyond.managed_paths import project_path
from rhinobeyond.plan.workspace import PlanArtifacts
from project import read_json, write_json


class Workspace:
    def __init__(self, locations: dict, store):
        self.locations, self.store = locations, store
        self.root = Path(locations["project_dir"])
        self.state_path = Path(locations["session_dir"]) / "work.json"
        self.artifacts = PlanArtifacts(
            store,
            self.root,
            Path(locations["storage"]) / "workspace-rename.json",
            read_json,
            write_json,
        )

    def _read_state(self):
        try:
            return read_json(self.state_path)
        except FileNotFoundError:
            return {}

    def current(self) -> dict:
        self.artifacts.recover()
        state = self._read_state()
        if not state.get("plan_id"):
            return {"plan_id": "", "version_no": None, "plan_artifact_dir": "", "artifact_dir": ""}
        plan = self.store.get_plan(state["plan_id"])
        if plan is None:
            raise ValueError("The selected Plan no longer exists.")
        selected = state.get("version_no", plan["version_no"])
        current = plan["version_no"]
        if selected != current:
            plan = self.store.get_plan(state["plan_id"], version_no=selected)
            if plan is None:
                raise ValueError(
                    "The selected Plan version no longer exists; select current work with plan_03-set_working tool."
                )
        return {
            "plan_id": state["plan_id"],
            "version_no": selected,
            "read_only": selected != current,
            "plan_artifact_dir": plan["plan_artifact_dir"],
            "artifact_dir": plan["artifact_dir"],
        }

    def artifact_path(self, work=None) -> Path:
        work = self.current() if work is None else work
        if work.get("read_only"):
            raise ValueError(
                "The selected Plan version is read-only. Call plan_03-set_working tool to select the current version before writing artifacts."
            )
        value = work.get("artifact_dir", "")
        if not value:
            raise ValueError("Select a working Plan with plan_03-set_working tool before writing artifacts.")
        self.artifacts.artifact_root(work["plan_artifact_dir"])
        target = project_path(value, base=self.root)
        for candidate in (target, target.parent):
            if candidate.exists() and not candidate.is_dir():
                raise ValueError(f"Artifact path exists and is not a directory: {candidate}")
        return target

    def script_output(self, work):
        """Return active working selection; script callers check artifact_path."""
        return work

    def _publish(self, plan):
        write_json(
            self.state_path,
            {
                "plan_id": plan["plan_id"],
                "version_no": plan["version_no"],
                "artifact_dir": plan["artifact_dir"],
            },
        )

    def set_working(
        self,
        plan_id: str,
        mode: str = "start",
        feedback: str = "",
        artifact_name: str = "",
        *,
        grounding: str | None = None,
        takeaways: str | None = None,
        design_rationale: str | None = None,
        output_refs: list[str] | None = None,
        completed_summary: str | None = None,
    ) -> dict:
        plan = self.artifacts.set_working(
            plan_id,
            mode=mode,
            feedback=feedback,
            artifact_name=artifact_name,
            grounding=grounding,
            takeaways=takeaways,
            design_rationale=design_rationale,
            output_refs=output_refs,
            completed_summary=completed_summary,
        )
        self._publish(plan)
        return plan

    def rename(self, name: str, plan_id: str = "") -> dict:
        target_id = plan_id or self.current()["plan_id"]
        result = self.artifacts.rename(name, target_id)
        if self._read_state().get("plan_id") == target_id:
            plan = self.store.get_plan(target_id)
            if plan is not None:
                self._publish(plan)
        return result
