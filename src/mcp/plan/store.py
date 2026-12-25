"""Feature-owned Phase/Plan/Step SQL for the composed AlmondStore facade."""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from almond_mcp.store_common import _utc_now, _json, _decode
from almond_mcp.plan.updates import StringListPatch, PlanningUpdate, apply_list_patch
from almond_mcp.plan.schema import previous_reference
from almond_mcp.plan.looping import LoopingStore, initialize_looping, loop_artifact_dir


INSPECTION_STEP_NAMES = {
    "define_criteria": "검수 대상과 영향을 받는 주변 관계의 판정 기준 정하기",
    "observe": "관계가 드러나는 뷰나 조회를 고르고 가려진 접합은 형상·치수 확인",
    "evaluate": "결함의 위치와 판단 근거를 기록하고 미확인 구간 구분",
    "report_findings": "검수 결과를 보고하고 수정한 곳은 같은 조건에서 재확인",
}


class StepPrerequisiteError(ValueError):
    code = "step_predecessor_incomplete"


class PlanningStore(LoopingStore):
    """Planning rules using the facade's shared connection and component reader."""

    def _initialize_generation_plans(self, connection: sqlite3.Connection) -> None:
        # Keep migration and baseline snapshots atomic, including direct-store callers.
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
        from almond_mcp.plan.schema import initialize_workflow
        initialize_workflow(connection)
        additions = {
            "generation_plans": {
                "title": "TEXT NOT NULL DEFAULT ''",
                "phase_id": "TEXT REFERENCES generation_phases(phase_id) ON DELETE RESTRICT",
                "revision": "INTEGER NOT NULL DEFAULT 0",
                "loop_no": "INTEGER NOT NULL DEFAULT 0 CHECK(loop_no>=0)",
                "depends_on_json": "TEXT NOT NULL DEFAULT '[]'",
                "previous_id": "TEXT",
                "artifact_dir": "TEXT NOT NULL DEFAULT ''",
                "artifact_refs_json": "TEXT NOT NULL DEFAULT '[]'",
                "parent_plan_json": "TEXT NOT NULL DEFAULT '[]'",
                "child_plan_json": "TEXT NOT NULL DEFAULT '[]'",
            },
            "generation_plan_steps": {
                "component_refs_set": "INTEGER NOT NULL DEFAULT 0 CHECK(component_refs_set IN (0, 1))",
                "step_type": "TEXT NOT NULL DEFAULT ''",
                "name": "TEXT NOT NULL DEFAULT ''",
                "legacy_step_id": "TEXT",
            },
            "generation_phases": {
                "depends_on_json": "TEXT NOT NULL DEFAULT '[]'",
                "previous_id": "TEXT",
            },
        }
        for table, columns in additions.items():
            present = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            for column, declaration in columns.items():
                if column not in present:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
                    if column == 'component_refs_set':
                        connection.execute('''UPDATE generation_plan_steps SET component_refs_set=1
                            WHERE EXISTS(SELECT 1 FROM generation_step_ontological r
                            WHERE r.plan_id=generation_plan_steps.plan_id AND r.step_id=generation_plan_steps.step_id)''')
        from almond_mcp.scene.schema import initialize_file_relations
        initialize_file_relations(self, connection)
        from almond_mcp.plan.schema import initialize_minute_timestamps
        initialize_minute_timestamps(connection)
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS plan_artifact_folder ON generation_plans(artifact_dir COLLATE NOCASE) WHERE artifact_dir <> ''")
        for table, field, target in (
            ("generation_plan_scenes", "scene_id", "scenes"),
        ):
            connection.execute(f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    plan_id TEXT NOT NULL REFERENCES generation_plans(plan_id) ON DELETE CASCADE,
                    {field} TEXT NOT NULL REFERENCES {target}({field}) ON DELETE RESTRICT,
                    position INTEGER NOT NULL,
                    PRIMARY KEY (plan_id, {field}),
                    UNIQUE (plan_id, position)
                )
            """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS generation_plan_revisions (
                plan_id TEXT NOT NULL REFERENCES generation_plans(plan_id) ON DELETE CASCADE,
                revision INTEGER NOT NULL,
                operation TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (plan_id, revision)
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO generation_plan_scenes(plan_id, scene_id, position)
            SELECT plan_id, scene_id, 0 FROM generation_plans WHERE scene_id IS NOT NULL
        """)
        from almond_mcp.plan.schema import initialize_step_identity
        initialize_step_identity(connection)
        initialize_looping(connection)
        from almond_mcp.plan.file_schema import migrate_plan_files
        for plan_id in migrate_plan_files(connection):
            if connection.execute("SELECT 1 FROM generation_plan_revisions WHERE plan_id=? LIMIT 1", (plan_id,)).fetchone():
                self._record_generation_revision(connection, plan_id, "migrate_plan_files")
        legacy = connection.execute("""
            SELECT plan_id FROM generation_plans p
            WHERE NOT EXISTS (
                SELECT 1 FROM generation_plan_revisions r WHERE r.plan_id = p.plan_id
            )
        """).fetchall()
        for row in legacy:
            snapshot = self._read_generation_plan(connection, row["plan_id"])
            connection.execute("""
                INSERT INTO generation_plan_revisions
                    (plan_id, revision, operation, snapshot_json, created_at)
                VALUES (?, ?, 'migration_baseline', ?, ?)
            """, (row["plan_id"], snapshot["revision"], _json(snapshot), _utc_now()))
        from almond_mcp.plan.schema import initialize_planning_details
        initialize_planning_details(self, connection)

    @staticmethod
    def _generation_text(value: str, field: str, *, allow_empty: bool = False) -> str:
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise ValueError(f"{field} must be a {'string' if allow_empty else 'nonempty string'}.")
        return value.strip()

    @staticmethod
    def _generation_status(value):
        from almond_mcp.plan.schema import STATUSES
        if not isinstance(value, str) or value.strip().lower() not in STATUSES:
            raise ValueError('Unsupported workflow status.')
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
        from almond_mcp.plan.schema import same_kind_ids
        return same_kind_ids(values, kind)

    @staticmethod
    def _generation_limit(limit: int) -> int:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer from 1 to 500.")
        return limit

    @staticmethod
    def _check_generation_revision(plan: dict | sqlite3.Row, expected_revision: int | None) -> None:
        if expected_revision is None:
            return
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("expected_revision must be a nonnegative integer.")
        if expected_revision != plan["revision"]:
            raise ValueError(
                (
                    'Plan revision conflict: expected {0}, current {1}. Read the current plan before updating; no change '
                    'was made.'
                ).format(expected_revision, plan['revision'])
            )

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
        candidates = [item[0] for item in connection.execute('''SELECT file_name
            FROM _legacy_phase_file_candidates WHERE phase_id=? ORDER BY position''', (phase_id,))]
        if candidates:
            result["legacy_file_candidates"] = candidates
        result["depends_on"] = _decode(result.pop("depends_on_json"), [])
        result["plan_count"] = connection.execute(
            "SELECT COUNT(*) FROM generation_plans WHERE phase_id = ?", (phase_id,)
        ).fetchone()[0]
        from almond_mcp.plan.schema import default_plan_title
        result["plan_titles"] = [row["title"] or default_plan_title(row["goal"]) for row in connection.execute(
            "SELECT title,goal FROM generation_plans WHERE phase_id=? ORDER BY created_at,plan_id", (phase_id,))]
        return result

    def create_phase(self, name: str, description: str = "", *,
                     status: str = "pending", depends_on: list[str] | None = None,
                     previous_id: str | None = None) -> dict[str, Any]:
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
                "INSERT INTO generation_phases(phase_id, name, description, created_at, updated_at, status, depends_on_json, previous_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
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
            status = current['status'] if status is None else self._generation_status(status)
            previous_id = current['previous_id'] if previous_id is None else previous_reference(previous_id, "phase")
            issues = []
            if isinstance(depends_on, StringListPatch):
                depends_on, issues = apply_list_patch(current['depends_on'], depends_on, "depends_on", kind="phase")
            else:
                depends_on = current['depends_on'] if depends_on is None else self._related_ids(depends_on, "phase")
            changed = (name,description,status,depends_on,previous_id) != (current['name'],current['description'],current['status'],current['depends_on'],current['previous_id'])
            if changed:
                connection.execute(
                    "UPDATE generation_phases SET name = ?, description = ?, status = ?, depends_on_json = ?, previous_id = ?, updated_at = ? WHERE phase_id = ?",
                    (name, description, status, _json(depends_on), previous_id, _utc_now(), phase_id),
                )
            result = self._read_generation_phase(connection, phase_id)
        return PlanningUpdate(result, changed, issues)

    def _read_generation_plan(self, connection, plan_id) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM generation_plans WHERE plan_id = ?", (plan_id,)
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        from almond_mcp.plan.schema import default_plan_title
        result["title"] = result["title"] or default_plan_title(result["goal"])
        phase = connection.execute("SELECT phase_id,name FROM generation_phases WHERE phase_id=?", (result["phase_id"],)).fetchone()
        result["phase"] = dict(phase) if phase else None
        result["depends_on"] = _decode(result.pop("depends_on_json"), [])
        result["artifact_refs"] = _decode(result.pop("artifact_refs_json"), [])
        result["parent_plan"] = _decode(result.pop("parent_plan_json"), [])
        result["child_plan"] = _decode(result.pop("child_plan_json"), [])
        loop = connection.execute("SELECT feedback FROM generation_plan_loops WHERE plan_id=? AND loop_no=?",
                                  (plan_id,result["loop_no"])).fetchone()
        result["feedback"] = loop[0] if loop else ""
        result["loop_artifact_dir"] = loop_artifact_dir(result)
        result["read_only"] = False
        for table, field, key in (
            ("generation_plan_scenes", "scene_id", "scene_ids"),
            ("_plan_component_refs", "component_id", "component_ids"),
            ("generation_plan_files", "file_name", "file_name"),
        ):
            result[key] = [item[field] for item in connection.execute(
                f"SELECT {field} FROM {table} WHERE plan_id = ? ORDER BY position", (plan_id,)
            )]
        result["steps"] = [
            {
                "step_id": step["step_id"], "step_type": step["step_type"],
                "name": step["name"], "position": step["position"],
                "kind": step["kind"], "status": step["status"], "loop_no": result["loop_no"],
                "depends_on": _decode(step["depends_on_json"], []),
                "input_refs": _decode(step["input_refs_json"], []),
                "output_refs": _decode(step["output_refs_json"], []),
                "takeaways": step["takeaways"], "design_rationale": step["design_rationale"],
            }
            for step in connection.execute(
                """SELECT s.*,r.status,r.input_refs_json,r.output_refs_json,r.takeaways,r.design_rationale
                   FROM generation_plan_steps s
                   JOIN generation_loop_steps r ON r.plan_id=s.plan_id AND r.step_id=s.step_id
                   WHERE s.plan_id=? AND r.loop_no=? ORDER BY s.position""", (plan_id,result["loop_no"])
            )
        ]
        return result

    def _record_generation_revision(self, connection, plan_id, operation, step_id=None) -> dict[str, Any]:
        now = _utc_now()
        loop_no = connection.execute("SELECT loop_no FROM generation_plans WHERE plan_id=?", (plan_id,)).fetchone()[0]
        revision = connection.execute("""SELECT COALESCE(MAX(revision),0)+1
            FROM generation_plan_revisions WHERE plan_id=? AND loop_no=?""", (plan_id,loop_no)).fetchone()[0]
        connection.execute(
            "UPDATE generation_plans SET revision = ?, updated_at = ? WHERE plan_id = ?",
            (revision, now, plan_id),
        )
        snapshot = self._read_generation_plan(connection, plan_id)
        connection.execute("""
            INSERT INTO generation_plan_revisions
                (plan_id, revision, operation, snapshot_json, created_at, loop_no, step_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (plan_id, revision, operation, _json(snapshot), now, loop_no, step_id))
        return snapshot

    def create_plan(
        self,
        goal: str,
        scope: str = "house",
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
        goal = self._generation_text(goal, "goal")
        from almond_mcp.plan.schema import default_plan_title
        title = default_plan_title(goal) if title is None else self._generation_text(title, "title")
        scope = self._generation_text(scope, "scope").lower()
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
        parent_plan = [] if parent_plan is None else parent_plan
        child_plan = [] if child_plan is None else child_plan
        templates = {


            "spatial_development": [
                ("inspect_context", "reason", []),
                ("inspect_surroundings", "reason", ["inspect_context"]),
                ("Explore_opportunities", "reason", ["inspect_surroundings"]),
                ("develop_options", "reason", ["Explore_opportunities"]),
                ("develop_model_and_drawings", "execute", ["develop_options"]),
                ("resolve_collisions", "resolve", ["develop_model_and_drawings"]),
                ("check_tectonic_consistency", "resolve", ["resolve_collisions"]),
                ("validate_spacial_relationships", "validate", ["check_tectonic_consistency"]),
                ("cleanup_intermediate_artifacts", "validate", ["validate_spacial_relationships"]),
            ],
            "drawing_development": [
                ("inspect_context", "reason", []),
                ("inspect_surroundings", "reason", ["inspect_context"]),
                ("explore_opportunities", "reason", ["inspect_surroundings"]),
                ("develop_options", "reason", ["explore_opportunities"]),
                ("develop_design_drawings", "execute", ["develop_options"]),
                ("resolve_spatial_conflicts", "resolve", ["develop_design_drawings"]),
                ("coordinate_drawings", "resolve", ["resolve_spatial_conflicts"]),
                ("validate_design_relationships", "validate", ["coordinate_drawings"]),
                ("cleanup_intermediate_artifacts", "validate", ["validate_design_relationships"]),
            ],
            "semantic_exploration": [
                ("inspect_context", "reason", []),
                ("inspect_surroundings", "reason", ["inspect_context"]),
                ("interpret_spatial_context", "reason", ["inspect_surroundings"]),
                ("report_findings", "reason", ["interpret_spatial_context"]),
            ],
            "plan_editing": [
                ("inspect_plan", "reason", []),
                ("define_changes", "reason", ["inspect_plan"]),
                ("edit_plan", "execute", ["define_changes"]),
                ("validate_plan", "validate", ["edit_plan"]),
            ],
            "model_revision": [
                ("inspect_context", "reason", []),
                ("identify_tectonic_system", "reason", ["inspect_context"]),
                ("diagnose_issue", "reason", ["identify_tectonic_system"]),
                ("define_changes", "reason", ["diagnose_issue"]),
                ("apply_changes", "execute", ["define_changes"]),
                ("resolve_collisions", "resolve", ["apply_changes"]),
                ("validate_impacts", "validate", ["resolve_collisions"]),
                ("final_validation", "validate", ["validate_impacts"]),
            ],
            "construction_detail": [
                ("inspect_context", "reason", []),
                ("review_system", "retrieve", ["inspect_context"]),
                ("resolve_detail", "reason", ["review_system"]),
                ("model_detail", "execute", ["resolve_detail"]),
                ("validate_detail", "validate", ["model_detail"]),
            ],
            "inspection": [
                ("define_criteria", "reason", []),
                ("observe", "retrieve", ["define_criteria"]),
                ("evaluate", "validate", ["observe"]),
                ("report_findings", "reason", ["evaluate"]),
            ],
            "structure": [
                ("inspect_existing_structure", "reason", []),
                ("programme", "reason", ["inspect_existing_structure"]),
                ("retrieve_structural_logic", "retrieve", ["programme"]),
                ("analyze_structure", "validate", ["retrieve_structural_logic"]),
                ("develop_structure_or_improvements", "reason", ["analyze_structure"]),
                ("apply_structure_changes", "execute", ["develop_structure_or_improvements"]),
                ("validate_structure", "validate", ["apply_structure_changes"]),
            ],
            "drawing": [
                ("define_drawing_scope", "reason", []),
                ("inspect_existing_drawings", "retrieve", ["define_drawing_scope"]),
                ("generate_or_update_drawings", "execute", ["inspect_existing_drawings"]),
                ("validate_drawing", "validate", ["generate_or_update_drawings"]),
                ("prepare_layout_or_export", "execute", ["validate_drawing"]),
            ],
            "component": [
                ("inspect_context", "reason", []),
                ("design", "reason", ["inspect_context"]),
                ("model", "execute", ["design"]),
                ("validate", "validate", ["model"]),
            ],
            "house": [
                ("programme", "reason", []),
                ("retrieve_structural_logic", "retrieve", ["programme"]),
                ("generate_structure", "execute", ["retrieve_structural_logic"]),
                ("validate_structure", "validate", ["generate_structure"]),
                ("define_rooms", "execute", ["validate_structure"]),
                ("retrieve_assets", "retrieve", ["define_rooms"]),
                ("place_assets", "execute", ["retrieve_assets"]),
                ("validate_layout", "validate", ["place_assets"]),
                ("resolve_collisions", "resolve", ["validate_layout"]),
                ("final_validation", "validate", ["resolve_collisions"]),
            ],
            "interior": [
                ("inspect_rooms", "reason", []),
                ("retrieve_assets", "retrieve", ["inspect_rooms"]),
                ("place_assets", "execute", ["retrieve_assets"]),
                ("validate_layout", "validate", ["place_assets"]),
                ("resolve_collisions", "resolve", ["validate_layout"]),
                ("final_validation", "validate", ["resolve_collisions"]),
            ],
        }
        plan_id = f"plan_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._validate_generation_refs(connection, scene_ids, component_ids, phase_id)
            file_names = self._plan_file_references(connection, [] if file_name is None else file_name)
            template = connection.execute('SELECT template_scope FROM planning_scopes WHERE scope=?', (scope,)).fetchone()
            if template is None:
                raise ValueError('Unknown scope; choose a value from planning_scopes.')
            connection.execute(
                """
                INSERT INTO generation_plans(
                    plan_id, scene_id, scope, goal, status, created_at, updated_at, phase_id, depends_on_json, title, previous_id,
                    parent_plan_json, child_plan_json
                ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (plan_id, scene_ids[0] if scene_ids else None, scope, goal, now, now, phase_id or None, _json(depends_on), title, previous_id,
                 _json(parent_plan), _json(child_plan)),
            )
            step_ids = {step_type: "step_" + uuid.uuid4().hex
                        for step_type, _, _ in templates[template[0]]}
            step_names = INSPECTION_STEP_NAMES if template[0] == "inspection" else {}
            for position, (step_type, kind, dependencies) in enumerate(templates[template[0]]):
                connection.execute(
                    """
                    INSERT INTO generation_plan_steps(
                        plan_id, step_id, step_type, name, position, kind, depends_on_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (plan_id, step_ids[step_type], step_type, step_names.get(step_type, step_type), position, kind,
                     _json([step_ids[item] for item in dependencies])),
                )
                connection.execute("INSERT INTO generation_loop_steps(plan_id,loop_no,step_id,status) VALUES(?,0,?,'pending')",
                                   (plan_id,step_ids[step_type]))
            self._write_generation_refs(connection, plan_id, scene_ids, component_ids)
            self._write_plan_files(connection, plan_id, file_names)
            result = self._record_generation_revision(connection, plan_id, "create_plan")
        return result

    def get_plan(self, plan_id: str, revision: int | None = None,
                 loop_no: int | None = None) -> dict[str, Any] | None:
        """Read current state or an immutable snapshot in the selected Loop."""
        if revision is not None and (type(revision) is not int or revision < 0):
            raise ValueError("revision must be a nonnegative integer.")
        with self._connect() as connection:
            connection.execute("BEGIN")
            current = connection.execute("SELECT loop_no FROM generation_plans WHERE plan_id=?", (plan_id,)).fetchone()
            if current is None:
                return None
            selected = current[0] if loop_no is None else self._loop_number(loop_no)
            if revision is None and selected == current[0]:
                return self._read_generation_plan(connection, plan_id)
            query = "SELECT snapshot_json FROM generation_plan_revisions WHERE plan_id=? AND loop_no=?"
            parameters = [plan_id, selected]
            if revision is not None:
                query += " AND revision=?"
                parameters.append(revision)
            row = connection.execute(query + " ORDER BY revision DESC LIMIT 1", parameters).fetchone()
            snapshot = _decode(row["snapshot_json"], None) if row else None
            if snapshot is not None:
                from almond_mcp.plan.schema import default_plan_title
                snapshot.setdefault("title", default_plan_title(snapshot["goal"]))
                snapshot.setdefault("phase", {"phase_id": snapshot["phase_id"], "name": None} if snapshot.get("phase_id") else None)
                for key, default in (("depends_on", []), ("previous_id", None), ("artifact_dir", ""), ("artifact_refs", []),
                                     ("parent_plan", []), ("child_plan", []), ("feedback", "")):
                    snapshot.setdefault(key, default)
                snapshot["loop_no"] = selected
                snapshot["read_only"] = True
                snapshot.setdefault("loop_artifact_dir", loop_artifact_dir(snapshot))
                from almond_mcp.plan.schema import snapshot_step_identity
                snapshot_step_identity(connection, snapshot)
                for step in snapshot.get("steps", []):
                    step["loop_no"] = selected
                    step.setdefault("takeaways", "")
                    step.setdefault("design_rationale", "")
            return snapshot

    def get_step(self, plan_id: str, step_id: str, revision: int | None = None,
                 loop_no: int | None = None) -> dict[str, Any] | None:
        """Query one indexed Plan/Loop/Step without loading unrelated records."""
        if revision is not None:
            plan = self.get_plan(plan_id, revision, loop_no)
            if plan is None:
                return None
            step = next((item for item in plan["steps"] if item["step_id"] == step_id), None)
            return {"plan_id": plan_id, "loop_no": plan["loop_no"], "revision": plan["revision"],
                    "read_only": True, "step": step} if step else None
        with self._connect() as connection:
            connection.execute("BEGIN")
            current = connection.execute("SELECT loop_no FROM generation_plans WHERE plan_id=?", (plan_id,)).fetchone()
            if current is None:
                return None
            selected = current[0] if loop_no is None else self._loop_number(loop_no)
            row = connection.execute("""SELECT s.step_id,s.step_type,s.name,r.status,r.input_refs_json,r.output_refs_json,
                r.takeaways,r.design_rationale,
                (SELECT MAX(revision) FROM generation_plan_revisions WHERE plan_id=r.plan_id AND loop_no=r.loop_no) AS revision
                FROM generation_plan_steps s JOIN generation_loop_steps r ON r.plan_id=s.plan_id AND r.step_id=s.step_id
                WHERE r.plan_id=? AND r.loop_no=? AND r.step_id=?""", (plan_id,selected,step_id)).fetchone()
            if row is None:
                return None
            return {"plan_id": plan_id, "loop_no": selected, "revision": row["revision"], "read_only": selected != current[0], "step": {
                "step_id": row["step_id"], "step_type": row["step_type"], "name": row["name"], "status": row["status"], "loop_no": selected,
                "input_refs": _decode(row["input_refs_json"], []), "output_refs": _decode(row["output_refs_json"], []),
                "takeaways": row["takeaways"], "design_rationale": row["design_rationale"]}}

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
            status = self._generation_text(status, "status").lower()
            if status not in {"pending", "running", "completed", "failed", "blocked", "paused"}:
                raise ValueError("Unsupported plan status.")
            clauses.append("p.status = ?")
            arguments.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._connect() as connection:
            connection.execute("BEGIN")
            total = connection.execute(
                "SELECT COUNT(*) FROM generation_plans p" + where, arguments
            ).fetchone()[0]
            rows = connection.execute(
                """SELECT p.plan_id,p.title,p.goal,p.scope,p.status,p.revision,p.loop_no,
                    (SELECT json_group_array(file_name) FROM (
                        SELECT file_name FROM generation_plan_files WHERE plan_id=p.plan_id ORDER BY position
                    )) AS file_names_json FROM generation_plans p""" + where + " ORDER BY p.updated_at DESC, p.plan_id LIMIT ?",
                [*arguments, limit],
            ).fetchall()
            plans = [dict(row) for row in rows]
            from almond_mcp.plan.schema import default_plan_title
            for plan in plans:
                goal = plan.pop("goal")
                plan["title"] = plan["title"] or default_plan_title(goal)
                plan["file_name"] = _decode(plan.pop("file_names_json"), [])
        return {"plans": plans, "total": total, "limit": limit, "truncated": total > len(plans)}

    def approved_loop_output(self, plan_id, loop_no, revision, step_id, *, confirmation_revision):
        """Validate local approval against the current, normally finished Loop."""
        with self._connect() as db:
            db.execute("BEGIN")
            plan = self._read_generation_plan(db, plan_id)
            if not plan or plan["loop_no"] != loop_no or plan["status"] != "completed":
                return None
            if plan["revision"] != confirmation_revision or confirmation_revision not in (revision, revision + 1):
                return None
            if not any(step["step_id"] == step_id for step in plan["steps"]):
                return None
            if any(step["status"] != "completed" for step in plan["steps"]):
                return None
            if confirmation_revision == revision:
                return plan

            # First approval may advance exactly one revision, changing only Plan status.
            row = db.execute("""SELECT snapshot_json FROM generation_plan_revisions
                WHERE plan_id=? AND loop_no=? AND revision=?""", (plan_id, loop_no, revision)).fetchone()
            if row is None:
                return None
            finished = _decode(row[0], {})
            if finished.get("status") == "completed":
                return None
            # A Phase rename updates its joined display name without revising the Plan.
            if finished.get("phase") and plan["phase"]:
                finished["phase"]["name"] = plan["phase"]["name"]
            finished.update(status="completed", revision=confirmation_revision, updated_at=plan["updated_at"])
            return plan if finished == plan else None

    def list_plan_revisions(self, plan_id: str, limit: int = 50,
                            loop_no: int | None = None, step_id: str = "") -> dict[str, Any]:
        limit = self._generation_limit(limit)
        clauses, parameters = ["plan_id=?"], [plan_id]
        if loop_no is not None:
            clauses.append("loop_no=?")
            parameters.append(self._loop_number(loop_no))
        if step_id:
            clauses.append("step_id=?")
            parameters.append(step_id)
        where = " AND ".join(clauses)
        with self._connect() as connection:
            connection.execute("BEGIN")
            if not connection.execute("SELECT 1 FROM generation_plans WHERE plan_id=?", (plan_id,)).fetchone():
                raise KeyError(f"Unknown plan_id: {plan_id}")
            total = connection.execute("SELECT COUNT(*) FROM generation_plan_revisions WHERE " + where, parameters).fetchone()[0]
            rows = connection.execute("SELECT loop_no,revision,operation,step_id,created_at FROM generation_plan_revisions WHERE " + where +
                                      " ORDER BY loop_no DESC,revision DESC LIMIT ?", [*parameters,limit]).fetchall()
        return {"plan_id": plan_id, "revisions": [dict(row) for row in rows],
                "total": total, "limit": limit, "truncated": total > len(rows)}

    def edit_plan(
        self, plan_id: str, goal: str | None = None, phase_id: str | None = None,
        scene_ids: list[str] | None = None, component_ids: list[str] | None = None,
        expected_revision: int | None = None, depends_on: list[str] | StringListPatch | None = None,
        status: str | None = None, artifact_refs: list[str] | None = None, title: str | None = None,
        previous_id: str | None = None,
        parent_plan: list[str] | None = None,
        child_plan: list[str] | None = None,
        loop_no: int | None = None,
        file_name: list[str] | None = None,
    ) -> PlanningUpdate:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            plan = self._read_generation_plan(connection, plan_id)
            if not plan:
                raise KeyError(f"Unknown plan_id: {plan_id}")
            self._check_current_loop(plan, loop_no, expected_revision)
            self._check_generation_revision(plan, expected_revision)
            goal = plan["goal"] if goal is None else self._generation_text(goal, "goal")
            title = plan["title"] if title is None else self._generation_text(title, "title")
            previous_id = plan["previous_id"] if previous_id is None else previous_reference(previous_id, "plan")
            parent_plan = plan["parent_plan"] if parent_plan is None else parent_plan
            child_plan = plan["child_plan"] if child_plan is None else child_plan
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
            status = plan["status"] if status is None else self._generation_text(status, "status").lower()
            if status not in {"pending", "running", "completed", "failed", "blocked", "paused"}:
                raise ValueError("Unsupported plan status.")
            artifact_refs = plan["artifact_refs"] if artifact_refs is None else self._generation_refs(artifact_refs, "artifact_refs")
            self._validate_generation_refs(connection, scene_ids, component_ids, phase_id)
            file_names = plan["file_name"] if file_name is None else self._plan_file_references(connection, file_name)
            if (goal, phase_id, scene_ids, component_ids, depends_on, status, artifact_refs, title, previous_id, parent_plan, child_plan, file_names) == (
                plan["goal"], plan["phase_id"], plan["scene_ids"], plan["component_ids"], plan["depends_on"], plan["status"], plan["artifact_refs"], plan["title"], plan["previous_id"],
                plan["parent_plan"], plan["child_plan"], plan["file_name"]
            ):
                return PlanningUpdate(plan, False, issues)
            connection.execute(
                "UPDATE generation_plans SET goal = ?, phase_id = ?, scene_id = ?, depends_on_json = ?, status = ?, artifact_refs_json = ?, title = ?, previous_id = ?, parent_plan_json = ?, child_plan_json = ? WHERE plan_id = ?",
                (goal, phase_id, scene_ids[0] if scene_ids else None, _json(depends_on), status, _json(artifact_refs), title, previous_id, _json(parent_plan), _json(child_plan), plan_id),
            )
            self._write_generation_refs(connection, plan_id, scene_ids, component_ids)
            if file_names != plan["file_name"]:
                self._write_plan_files(connection, plan_id, file_names)
            result = self._record_generation_revision(connection, plan_id, "update_plan")
            plan_completed = plan["status"] != "completed" and result["status"] == "completed"
        return PlanningUpdate(result, True, issues, plan_completed=plan_completed)

    def _check_step_update_plan(self, plan, plan_id, expected_revision, loop_no):
        if not plan:
            raise KeyError(f"Unknown plan_id: {plan_id}")
        self._check_current_loop(plan, loop_no, expected_revision)
        self._check_generation_revision(plan, expected_revision)

    def _read_step_update(self, connection, plan_id, step_id, expected_revision, loop_no, *, for_edit=False):
        edit_columns = ", s.input_refs_json, s.output_refs_json, s.takeaways, s.design_rationale" if for_edit else ""
        row = connection.execute(f"""
            SELECT p.plan_id, p.status AS plan_status, p.loop_no, p.revision, s.step_id, s.status{edit_columns}
            FROM generation_plans p
            LEFT JOIN generation_loop_steps s
                ON s.plan_id = p.plan_id AND s.loop_no = p.loop_no AND s.step_id = ?
            WHERE p.plan_id = ?
        """, (step_id, plan_id)).fetchone()
        self._check_step_update_plan(row, plan_id, expected_revision, loop_no)
        if row["step_id"] is None:
            raise KeyError(f"Unknown step_id: {step_id}")
        return row

    def _selection_target(self, connection, plan_id, step_id, loop_no):
        # Validate the working Step inside the caller's existing folder-claim transaction.
        plan = self._read_generation_plan(connection, plan_id)
        if plan is None:
            raise KeyError(f"Unknown plan_id: {plan_id}")
        self._check_current_loop(plan, loop_no)
        if step_id and not any(step["step_id"] == step_id for step in plan["steps"]):
            raise KeyError(f"Unknown step_id: {step_id}")
        previous = self._ready_predecessor(connection, plan_id, step_id, plan["loop_no"]) if step_id else None
        return plan, previous

    def _ready_predecessor(self, connection, plan_id, step_id, loop_no):
        # Only the nearest earlier definition in this Plan owns the prerequisite.
        previous = connection.execute("""
            SELECT prev.step_id, steps.status, steps.takeaways, steps.design_rationale
            FROM generation_plan_steps target
            JOIN generation_plan_steps prev ON prev.plan_id = target.plan_id AND prev.position < target.position
            LEFT JOIN generation_loop_steps steps ON steps.plan_id = prev.plan_id
                AND steps.step_id = prev.step_id AND steps.loop_no = ?
            WHERE target.plan_id = ? AND target.step_id = ?
            ORDER BY prev.position DESC LIMIT 1
        """, (loop_no, plan_id, step_id)).fetchone()
        if previous is not None and previous["status"] != "completed":
            raise StepPrerequisiteError(f"Complete previous Step {previous['step_id']} in Plan {plan_id}, Loop {loop_no}, "
                                        "with plan_11-next_step tool if it is active on this connection, or "
                                        "plan_12-update tool (target=step, status=completed) otherwise.")
        return previous

    def read_step_completion(self, plan_id, step_id, expected_revision, loop_no, *, requested_status=None):
        """Read current Plan and Step acknowledgement fields for completion."""
        with self._connect() as connection:
            connection.execute("BEGIN")
            row = self._read_step_update(connection, plan_id, step_id, expected_revision, loop_no)
            if requested_status == "completed":
                self._ready_predecessor(connection, plan_id, step_id, row["loop_no"])

        plan = {"plan_id": row["plan_id"], "status": row["plan_status"],
                "loop_no": row["loop_no"], "revision": row["revision"]}
        step = {"step_id": row["step_id"], "status": row["status"], "loop_no": row["loop_no"]}
        return plan, step

    def update_plan_step(
        self,
        plan_id: str,
        step_id: str,
        status: str | None = None,
        input_refs: list[str] | None = None,
        output_refs: list[str] | None = None,
        expected_revision: int | None = None,
        loop_no: int | None = None,
        *,
        takeaways: str | None = None,
        design_rationale: str | None = None,
    ) -> dict[str, Any]:
        return self.edit_step(plan_id, step_id, status, input_refs, output_refs, expected_revision, loop_no,
                              takeaways=takeaways, design_rationale=design_rationale).record

    def edit_step(
        self, plan_id: str, step_id: str, status: str | None = None,
        input_refs: list[str] | None = None,
        output_refs: list[str] | None = None,
        expected_revision: int | None = None,
        loop_no: int | None = None,
        *,
        takeaways: str | None = None,
        design_rationale: str | None = None,
    ) -> PlanningUpdate:
        if status is not None:
            status = self._generation_text(status, "status").lower()
            if status not in {"pending", "running", "completed", "failed", "blocked", "paused"}:
                raise ValueError("Unsupported step status.")
        for field, value in (("takeaways", takeaways), ("design_rationale", design_rationale)):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{field} must be a string.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            step = self._read_step_update(connection, plan_id, step_id, expected_revision, loop_no, for_edit=True)
            if status in {"running", "completed"}:
                self._ready_predecessor(connection, plan_id, step_id, step["loop_no"])
            current_inputs = _decode(step["input_refs_json"], [])
            current_outputs = _decode(step["output_refs_json"], [])

            status = step["status"] if status is None else status
            inputs = current_inputs if input_refs is None else self._generation_refs(input_refs, "input_refs")
            outputs = current_outputs if output_refs is None else self._generation_refs(output_refs, "output_refs")
            takeaways = step["takeaways"] if takeaways is None else takeaways
            design_rationale = step["design_rationale"] if design_rationale is None else design_rationale
            if (status, inputs, outputs, takeaways, design_rationale) == (
                step["status"], current_inputs, current_outputs, step["takeaways"], step["design_rationale"]
            ):
                return PlanningUpdate(self._read_generation_plan(connection, plan_id), False, [])
            connection.execute(
                """
                UPDATE generation_loop_steps
                SET status = ?, input_refs_json = ?, output_refs_json = ?, takeaways = ?, design_rationale = ?
                WHERE plan_id = ? AND loop_no = ? AND step_id = ?
                """,
                (status, _json(inputs), _json(outputs), takeaways, design_rationale, plan_id, step["loop_no"], step_id),
            )
            # Plan status is an explicit decision, not an aggregate of Steps.
            result = self._record_generation_revision(connection, plan_id, "update_step:" + step_id, step_id)
        return PlanningUpdate(result, True, [])
