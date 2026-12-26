"""Feature-owned Phase/Plan/Version SQL for the composed RhinoBeyondStore facade."""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from rhinobeyond.plan.schema import default_plan_title, previous_reference
from rhinobeyond.plan.updates import PlanningUpdate, StringListPatch, apply_list_patch
from rhinobeyond.store_common import _decode, _json, _utc_now


class PlanningStore:
    """Planning rules using the facade's shared connection and component reader."""

    def _initialize_generation_plans(self, connection: sqlite3.Connection) -> None:
        if not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS generation_phases (
                phase_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        from rhinobeyond.plan.schema import initialize_minute_timestamps, initialize_workflow
        initialize_workflow(connection)
        phase_columns = {row["name"] for row in connection.execute("PRAGMA table_info(generation_phases)")}
        for column, declaration in (
            ("depends_on_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("previous_id", "TEXT"),
        ):
            if column not in phase_columns:
                connection.execute(f"ALTER TABLE generation_phases ADD COLUMN {column} {declaration}")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS generation_plans (
                plan_id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '',
                phase_id TEXT REFERENCES generation_phases(phase_id) ON DELETE RESTRICT,
                scene_id TEXT REFERENCES scenes(scene_id) ON DELETE SET NULL,
                version_no INTEGER NOT NULL DEFAULT 1 CHECK(version_no >= 1),
                artifact_dir TEXT NOT NULL DEFAULT '',
                completed_summary TEXT NOT NULL DEFAULT '',
                depends_on_json TEXT NOT NULL DEFAULT '[]',
                previous_id TEXT,
                parent_plan_json TEXT NOT NULL DEFAULT '[]',
                child_plan_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS plan_versions (
                plan_id TEXT NOT NULL REFERENCES generation_plans(plan_id) ON DELETE CASCADE,
                version_no INTEGER NOT NULL CHECK(version_no >= 1),
                grounding TEXT NOT NULL DEFAULT '',
                goal TEXT NOT NULL DEFAULT '',
                takeaways TEXT NOT NULL DEFAULT '',
                design_rationale TEXT NOT NULL DEFAULT '',
                input_refs_json TEXT NOT NULL DEFAULT '[]',
                output_refs_json TEXT NOT NULL DEFAULT '[]',
                artifact_refs_json TEXT NOT NULL DEFAULT '[]',
                artifact_dir TEXT NOT NULL DEFAULT '',
                feedback TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending' REFERENCES workflow_statuses(status) ON DELETE RESTRICT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (plan_id, version_no)
            )
        """)
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS plan_artifact_folder "
            "ON generation_plans(artifact_dir COLLATE NOCASE) WHERE artifact_dir <> ''"
        )
        connection.execute("""
            CREATE TABLE IF NOT EXISTS generation_plan_scenes (
                plan_id TEXT NOT NULL REFERENCES generation_plans(plan_id) ON DELETE CASCADE,
                scene_id TEXT NOT NULL REFERENCES scenes(scene_id) ON DELETE RESTRICT,
                position INTEGER NOT NULL,
                PRIMARY KEY (plan_id, scene_id),
                UNIQUE (plan_id, position)
            )
        """)

        from rhinobeyond.scene.schema import initialize_file_relations
        initialize_file_relations(self, connection)
        initialize_minute_timestamps(connection)
        from rhinobeyond.plan.file_schema import migrate_plan_files
        migrate_plan_files(connection)

    @staticmethod
    def _generation_text(value: str, field: str, *, allow_empty: bool = False) -> str:
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise ValueError(f"{field} must be a {'string' if allow_empty else 'nonempty string'}.")
        return value.strip()

    @staticmethod
    def _generation_status(value):
        from rhinobeyond.plan.schema import STATUSES
        if not isinstance(value, str) or value.strip().lower() not in STATUSES:
            raise ValueError("Unsupported workflow status.")
        return value.strip().lower()

    @staticmethod
    def _generation_refs(values: list[str], field: str) -> list[str]:
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise ValueError(f"{field} must be a list of nonempty strings.")
        return list(dict.fromkeys(value.strip() for value in values))

    @staticmethod
    def _related_ids(values: list[str], kind: str = "plan") -> list[str]:
        from rhinobeyond.plan.schema import same_kind_ids
        return same_kind_ids(values, kind)

    @staticmethod
    def _generation_limit(limit: int) -> int:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer from 1 to 500.")
        return limit

    @staticmethod
    def _version_number(value: int) -> int:
        if type(value) is not int or value < 1:
            raise ValueError("version_no must be an integer >= 1.")
        return value

    @staticmethod
    def _validate_generation_refs(connection, scene_ids, component_ids, phase_id=None) -> None:
        for scene_id in scene_ids:
            if not connection.execute("SELECT 1 FROM scenes WHERE scene_id = ?", (scene_id,)).fetchone():
                raise KeyError(f"Unknown scene_id: {scene_id}")
        for component_id in component_ids:
            row = connection.execute(
                "SELECT model_path FROM _component_records WHERE component_id = ?", (component_id,)
            ).fetchone()
            if not row:
                raise KeyError(f"Unknown component_id: {component_id}")
            if not row["model_path"] or not row["model_path"].strip():
                raise ValueError(f"Component {component_id} has no registered model_path.")
        if phase_id and not connection.execute(
            "SELECT 1 FROM generation_phases WHERE phase_id = ?", (phase_id,)
        ).fetchone():
            raise KeyError(f"Unknown phase_id: {phase_id}")

    def _write_generation_refs(self, connection, plan_id, scene_ids, component_ids) -> None:
        component_ids = self._canonical_component_refs(connection, component_ids)
        for table, field, values in (
            ("generation_plan_scenes", "scene_id", scene_ids),
            ("generation_plan_ontological", "ontological_id", component_ids),
        ):
            connection.execute(f"DELETE FROM {table} WHERE plan_id = ?", (plan_id,))
            connection.executemany(
                f"INSERT INTO {table}(plan_id, {field}, position) VALUES (?, ?, ?)",
                [(plan_id, value, index) for index, value in enumerate(values)],
            )

    @staticmethod
    def _read_generation_phase(connection, phase_id) -> dict[str, Any] | None:
        row = connection.execute(
            """SELECT phase_id,name,description,created_at,updated_at,status,depends_on_json,previous_id
               FROM generation_phases WHERE phase_id=?""", (phase_id,)
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        has_candidates = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='_legacy_phase_file_candidates'"
        ).fetchone()
        if has_candidates:
            candidates = [item[0] for item in connection.execute(
                "SELECT file_name FROM _legacy_phase_file_candidates WHERE phase_id=? ORDER BY position",
                (phase_id,),
            )]
            if candidates:
                result["legacy_file_candidates"] = candidates
        result["depends_on"] = _decode(result.pop("depends_on_json"), [])
        result["plan_count"] = connection.execute(
            "SELECT COUNT(*) FROM generation_plans WHERE phase_id = ?", (phase_id,)
        ).fetchone()[0]
        result["plan_titles"] = [
            r["title"] or "Untitled Plan"
            for r in connection.execute(
                "SELECT title FROM generation_plans WHERE phase_id=? ORDER BY created_at,plan_id", (phase_id,)
            )
        ]
        return result

    def create_phase(
        self, name: str, description: str = "", *,
        status: str = "pending", depends_on: list[str] | None = None,
        previous_id: str | None = None,
    ) -> dict[str, Any]:
        name = self._generation_text(name, "name")
        description = self._generation_text(description, "description", allow_empty=True)
        status = self._generation_status(status)
        depends_on = self._related_ids([] if depends_on is None else depends_on, "phase")
        previous_id = previous_reference(previous_id, "phase")
        phase_id = f"phase_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO generation_phases(phase_id, name, description, created_at, updated_at, status, depends_on_json, previous_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (phase_id, name, description, now, now, status, _json(depends_on), previous_id),
            )
            result = self._read_generation_phase(connection, phase_id)
        return result

    def get_phase(self, phase_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            connection.execute("BEGIN")
            return self._read_generation_phase(connection, phase_id)

    def list_phases(self, limit: int = 50) -> dict[str, Any]:
        limit = self._generation_limit(limit)
        with self._connect() as connection:
            connection.execute("BEGIN")
            total = connection.execute("SELECT COUNT(*) FROM generation_phases").fetchone()[0]
            rows = connection.execute(
                "SELECT phase_id FROM generation_phases ORDER BY created_at, phase_id LIMIT ?", (limit,)
            ).fetchall()
            phases = [self._read_generation_phase(connection, row["phase_id"]) for row in rows]
        return {"phases": phases, "total": total, "limit": limit, "truncated": total > len(phases)}

    def update_phase(
        self, phase_id: str, name: str | None = None, description: str | None = None,
        *, status: str | None = None,
        depends_on: list[str] | None = None,
        previous_id: str | None = None,
    ) -> dict[str, Any]:
        return self.edit_phase(phase_id, name, description, status=status, depends_on=depends_on, previous_id=previous_id).record

    def edit_phase(
        self, phase_id: str, name: str | None = None, description: str | None = None,
        *, status: str | None = None,
        depends_on: list[str] | StringListPatch | None = None,
        previous_id: str | None = None,
    ) -> PlanningUpdate:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = self._read_generation_phase(connection, phase_id)
            if not current:
                raise KeyError(f"Unknown phase_id: {phase_id}")
            name = current["name"] if name is None else self._generation_text(name, "name")
            description = current["description"] if description is None else self._generation_text(
                description, "description", allow_empty=True
            )
            status = current["status"] if status is None else self._generation_status(status)
            previous_id = current["previous_id"] if previous_id is None else previous_reference(previous_id, "phase")
            issues = []
            if isinstance(depends_on, StringListPatch):
                depends_on, issues = apply_list_patch(current["depends_on"], depends_on, "depends_on", kind="phase")
            else:
                depends_on = current["depends_on"] if depends_on is None else self._related_ids(depends_on, "phase")
            changed = (name, description, status, depends_on, previous_id) != (
                current["name"], current["description"], current["status"], current["depends_on"], current["previous_id"]
            )
            if changed:
                connection.execute(
                    "UPDATE generation_phases SET name = ?, description = ?, status = ?, depends_on_json = ?, previous_id = ?, updated_at = ? "
                    "WHERE phase_id = ?",
                    (name, description, status, _json(depends_on), previous_id, _utc_now(), phase_id),
                )
            result = self._read_generation_phase(connection, phase_id)
        return PlanningUpdate(result, changed, issues)

    def _read_generation_plan(self, connection, plan_id: str, *, version_no: int | None = None) -> dict[str, Any] | None:
        plan_row = connection.execute(
            "SELECT * FROM generation_plans WHERE plan_id = ?", (plan_id,)
        ).fetchone()
        if not plan_row:
            return None
        current_version = plan_row["version_no"]
        selected_version = current_version if version_no is None else self._version_number(version_no)
        ver_row = connection.execute(
            "SELECT * FROM plan_versions WHERE plan_id = ? AND version_no = ?",
            (plan_id, selected_version),
        ).fetchone()
        if not ver_row:
            return None
        phase = connection.execute(
            "SELECT phase_id, name FROM generation_phases WHERE phase_id = ?", (plan_row["phase_id"],)
        ).fetchone()
        result: dict[str, Any] = {
            "plan_id": plan_id,
            "title": plan_row["title"] or default_plan_title(ver_row["goal"] or ver_row["grounding"]),
            "phase_id": plan_row["phase_id"],
            "phase": dict(phase) if phase else None,
            "version_no": selected_version,
            "current_version_no": current_version,
            "read_only": selected_version != current_version,
            "plan_artifact_dir": plan_row["artifact_dir"],
            "completed_summary": plan_row["completed_summary"] if "completed_summary" in plan_row.keys() else "",
            "artifact_dir": ver_row["artifact_dir"],
            "grounding": ver_row["grounding"],
            "goal": ver_row["goal"],
            "takeaways": ver_row["takeaways"],
            "design_rationale": ver_row["design_rationale"],
            "input_refs": _decode(ver_row["input_refs_json"], []),
            "output_refs": _decode(ver_row["output_refs_json"], []),
            "artifact_refs": _decode(ver_row["artifact_refs_json"], []),
            "feedback": ver_row["feedback"],
            "status": ver_row["status"],
            "depends_on": _decode(plan_row["depends_on_json"], []),
            "previous_id": plan_row["previous_id"],
            "parent_plan": _decode(plan_row["parent_plan_json"], []),
            "child_plan": _decode(plan_row["child_plan_json"], []),
            "created_at": ver_row["created_at"],
            "updated_at": ver_row["updated_at"],
        }
        for table, field, key in (
            ("generation_plan_scenes", "scene_id", "scene_ids"),
            ("_plan_component_refs", "component_id", "component_ids"),
            ("generation_plan_files", "file_name", "file_name"),
        ):
            result[key] = [item[field] for item in connection.execute(
                f"SELECT {field} FROM {table} WHERE plan_id = ? ORDER BY position", (plan_id,)
            )]
        return result

    def _touch_generation_plan(self, connection, plan_id: str) -> dict[str, Any]:
        now = _utc_now()
        version_no = connection.execute(
            "SELECT version_no FROM generation_plans WHERE plan_id=?", (plan_id,)
        ).fetchone()[0]
        connection.execute(
            "UPDATE plan_versions SET updated_at = ? WHERE plan_id = ? AND version_no = ?",
            (now, plan_id, version_no),
        )
        connection.execute(
            "UPDATE generation_plans SET updated_at = ? WHERE plan_id = ?",
            (now, plan_id),
        )
        return self._read_generation_plan(connection, plan_id)

    def create_plan(
        self,
        goal: str = "",
        grounding: str = "",
        scene_id: str = "",
        phase_id: str = "",
        scene_ids: list[str] | None = None,
        component_ids: list[str] | None = None,
        depends_on: list[str] | None = None,
        title: str | None = None,
        previous_id: str | None = None,
        parent_plan: list[str] | None = None,
        child_plan: list[str] | None = None,
        file_name: list[str] | None = None,
    ) -> dict[str, Any]:
        goal = self._generation_text(goal, "goal", allow_empty=True)
        grounding = self._generation_text(grounding, "grounding", allow_empty=True)
        if title is not None:
            title = self._generation_text(title, "title")
        else:
            if not goal and not grounding:
                raise ValueError("Provide at least one of title, goal, or grounding.")
            title = default_plan_title(goal or grounding)
        scene_id = self._generation_text(scene_id, "scene_id", allow_empty=True)
        phase_id = self._generation_text(phase_id, "phase_id", allow_empty=True)
        scene_ids = self._generation_refs(
            ([scene_id] if scene_id else []) if scene_ids is None else scene_ids, "scene_ids"
        )
        if scene_id and (not scene_ids or scene_ids[0] != scene_id):
            raise ValueError("scene_id must match the first entry of scene_ids when both are supplied.")
        component_ids = self._generation_refs([] if component_ids is None else component_ids, "component_ids")
        depends_on = self._related_ids([] if depends_on is None else depends_on)
        previous_id = previous_reference(previous_id, "plan")
        parent_plan = [] if parent_plan is None else self._generation_refs(parent_plan, "parent_plan")
        child_plan = [] if child_plan is None else self._generation_refs(child_plan, "child_plan")
        plan_id = f"plan_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._validate_generation_refs(connection, scene_ids, component_ids, phase_id)
            file_names = self._plan_file_references(connection, [] if file_name is None else file_name)
            connection.execute(
                """
                INSERT INTO generation_plans(
                    plan_id, title, phase_id, scene_id, version_no, artifact_dir,
                    depends_on_json, previous_id, parent_plan_json, child_plan_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, '', ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id, title, phase_id or None, scene_ids[0] if scene_ids else None,
                    _json(depends_on), previous_id, _json(parent_plan), _json(child_plan), now, now,
                ),
            )
            connection.execute(
                """
                INSERT INTO plan_versions(
                    plan_id, version_no, grounding, goal, status, created_at, updated_at
                ) VALUES (?, 1, ?, ?, 'pending', ?, ?)
                """,
                (plan_id, grounding, goal, now, now),
            )
            self._write_generation_refs(connection, plan_id, scene_ids, component_ids)
            self._write_plan_files(connection, plan_id, file_names)
            result = self._read_generation_plan(connection, plan_id)
        return result

    def get_plan(
        self, plan_id: str, version_no: int | None = None,
    ) -> dict[str, Any] | None:
        """Read current or historical Version of a Plan."""
        if version_no is not None:
            self._version_number(version_no)
        with self._connect() as connection:
            connection.execute("BEGIN")
            current = connection.execute(
                "SELECT version_no FROM generation_plans WHERE plan_id=?", (plan_id,)
            ).fetchone()
            if current is None:
                return None
            selected = current[0] if version_no is None else version_no
            return self._read_generation_plan(connection, plan_id, version_no=selected)

    def list_plans(
        self, phase_id: str = "", scene_id: str = "", status: str = "", limit: int = 50,
    ) -> dict[str, Any]:
        limit = self._generation_limit(limit)
        clauses, arguments = [], []
        if phase_id:
            clauses.append("p.phase_id = ?")
            arguments.append(phase_id)
        if scene_id:
            clauses.append("EXISTS (SELECT 1 FROM generation_plan_scenes s WHERE s.plan_id = p.plan_id AND s.scene_id = ?)")
            arguments.append(scene_id)
        if status:
            status = self._generation_status(status)
            clauses.append("v.status = ?")
            arguments.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._connect() as connection:
            connection.execute("BEGIN")
            total = connection.execute(
                "SELECT COUNT(*) FROM generation_plans p "
                "JOIN plan_versions v ON v.plan_id = p.plan_id AND v.version_no = p.version_no" + where,
                arguments,
            ).fetchone()[0]
            rows = connection.execute(
                """
                SELECT p.plan_id, p.title, p.version_no, v.status, p.completed_summary,
                    (SELECT json_group_array(file_name) FROM (
                        SELECT file_name FROM generation_plan_files WHERE plan_id=p.plan_id ORDER BY position
                    )) AS file_names_json
                FROM generation_plans p
                JOIN plan_versions v ON v.plan_id = p.plan_id AND v.version_no = p.version_no
                """ + where + " ORDER BY v.updated_at DESC, p.plan_id LIMIT ?",
                [*arguments, limit],
            ).fetchall()
            plans = []
            for row in rows:
                item = dict(row)
                item["file_name"] = _decode(item.pop("file_names_json"), [])
                plans.append(item)
        return {"plans": plans, "total": total, "limit": limit, "truncated": total > len(plans)}

    def list_versions(self, plan_id: str, limit: int = 50) -> dict[str, Any]:
        limit = self._generation_limit(limit)
        with self._connect() as connection:
            connection.execute("BEGIN")
            plan_row = connection.execute(
                "SELECT version_no FROM generation_plans WHERE plan_id=?", (plan_id,)
            ).fetchone()
            if plan_row is None:
                raise KeyError(f"Unknown plan_id: {plan_id}")
            total = connection.execute(
                "SELECT COUNT(*) FROM plan_versions WHERE plan_id=?", (plan_id,)
            ).fetchone()[0]
            rows = connection.execute(
                """
                SELECT version_no, status, artifact_dir, feedback, created_at, updated_at
                FROM plan_versions WHERE plan_id=? ORDER BY version_no ASC LIMIT ?
                """,
                (plan_id, limit),
            ).fetchall()
            versions = [dict(row) for row in rows]
        return {
            "plan_id": plan_id,
            "version_no": plan_row["version_no"],
            "versions": versions,
            "total": total,
            "limit": limit,
            "truncated": total > len(versions),
        }

    def edit_plan(
        self,
        plan_id: str,
        *,
        title: str | None = None,
        grounding: str | None = None,
        goal: str | None = None,
        takeaways: str | None = None,
        design_rationale: str | None = None,
        completed_summary: str | None = None,
        input_refs: list[str] | None = None,
        output_refs: list[str] | None = None,
        artifact_refs: list[str] | None = None,
        feedback: str | None = None,
        status: str | None = None,
        phase_id: str | None = None,
        file_name: list[str] | None = None,
        scene_ids: list[str] | None = None,
        component_ids: list[str] | None = None,
        depends_on: list[str] | StringListPatch | None = None,
        previous_id: str | None = None,
        parent_plan: list[str] | None = None,
        child_plan: list[str] | None = None,
    ) -> PlanningUpdate:
        for field, value in (
            ("grounding", grounding),
            ("goal", goal),
            ("takeaways", takeaways),
            ("design_rationale", design_rationale),
            ("completed_summary", completed_summary),
            ("feedback", feedback),
        ):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{field} must be a string.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            plan = self._read_generation_plan(connection, plan_id)
            if not plan:
                raise KeyError(f"Unknown plan_id: {plan_id}")
            title = plan["title"] if title is None else self._generation_text(title, "title")
            grounding = plan["grounding"] if grounding is None else grounding
            goal = plan["goal"] if goal is None else goal
            takeaways = plan["takeaways"] if takeaways is None else takeaways
            design_rationale = plan["design_rationale"] if design_rationale is None else design_rationale
            completed_summary = plan["completed_summary"] if completed_summary is None else completed_summary
            feedback = plan["feedback"] if feedback is None else feedback
            input_refs = plan["input_refs"] if input_refs is None else self._generation_refs(input_refs, "input_refs")
            output_refs = plan["output_refs"] if output_refs is None else self._generation_refs(output_refs, "output_refs")
            artifact_refs = plan["artifact_refs"] if artifact_refs is None else self._generation_refs(artifact_refs, "artifact_refs")
            status = plan["status"] if status is None else self._generation_status(status)
            previous_id = plan["previous_id"] if previous_id is None else previous_reference(previous_id, "plan")
            parent_plan = plan["parent_plan"] if parent_plan is None else self._generation_refs(parent_plan, "parent_plan")
            child_plan = plan["child_plan"] if child_plan is None else self._generation_refs(child_plan, "child_plan")
            phase_id = plan["phase_id"] if phase_id is None else (
                self._generation_text(phase_id, "phase_id", allow_empty=True) or None
            )
            scene_ids = plan["scene_ids"] if scene_ids is None else self._generation_refs(scene_ids, "scene_ids")
            component_ids = plan["component_ids"] if component_ids is None else self._generation_refs(component_ids, "component_ids")
            issues = []
            if isinstance(depends_on, StringListPatch):
                depends_on, issues = apply_list_patch(plan["depends_on"], depends_on, "depends_on", kind="plan")
            else:
                depends_on = plan["depends_on"] if depends_on is None else self._related_ids(depends_on)
            self._validate_generation_refs(connection, scene_ids, component_ids, phase_id)
            file_names = plan["file_name"] if file_name is None else self._plan_file_references(connection, file_name)

            new_values = (
                title, grounding, goal, takeaways, design_rationale, completed_summary, input_refs, output_refs,
                artifact_refs, feedback, status, phase_id, scene_ids, component_ids,
                depends_on, previous_id, parent_plan, child_plan, file_names,
            )
            old_values = (
                plan["title"], plan["grounding"], plan["goal"], plan["takeaways"], plan["design_rationale"],
                plan["completed_summary"], plan["input_refs"], plan["output_refs"], plan["artifact_refs"],
                plan["feedback"], plan["status"], plan["phase_id"], plan["scene_ids"], plan["component_ids"],
                plan["depends_on"], plan["previous_id"], plan["parent_plan"], plan["child_plan"], plan["file_name"],
            )
            if new_values == old_values:
                return PlanningUpdate(plan, False, issues)
            connection.execute(
                """
                UPDATE generation_plans
                SET title = ?, phase_id = ?, scene_id = ?, completed_summary = ?, depends_on_json = ?,
                    previous_id = ?, parent_plan_json = ?, child_plan_json = ?
                WHERE plan_id = ?
                """,
                (
                    title, phase_id, scene_ids[0] if scene_ids else None, completed_summary, _json(depends_on),
                    previous_id, _json(parent_plan), _json(child_plan), plan_id,
                ),
            )
            connection.execute(
                """
                UPDATE plan_versions
                SET grounding = ?, goal = ?, takeaways = ?, design_rationale = ?,
                    input_refs_json = ?, output_refs_json = ?, artifact_refs_json = ?,
                    feedback = ?, status = ?
                WHERE plan_id = ? AND version_no = ?
                """,
                (
                    grounding, goal, takeaways, design_rationale,
                    _json(input_refs), _json(output_refs), _json(artifact_refs),
                    feedback, status, plan_id, plan["version_no"],
                ),
            )
            self._write_generation_refs(connection, plan_id, scene_ids, component_ids)
            if file_names != plan["file_name"]:
                self._write_plan_files(connection, plan_id, file_names)
            result = self._touch_generation_plan(connection, plan_id)
            plan_completed = plan["status"] != "completed" and result["status"] == "completed"
        return PlanningUpdate(result, True, issues, plan_completed=plan_completed)
