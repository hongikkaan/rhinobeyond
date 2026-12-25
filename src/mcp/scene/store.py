"""Scene metadata, object membership and live geometry."""
from __future__ import annotations

from contextlib import contextmanager
import sqlite3
from typing import Any
import uuid

from almond_mcp.store_common import _json, _utc_now


UNTITLED_SCENE = "Untitled scene"


class ScenesStore:
    """Scene metadata, membership overrides and live object observations."""

    def list_scenes(self, name: str = "", file_name: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """List project metadata in one query, without recursive geometry reads."""
        if not isinstance(name, str) or not isinstance(file_name, str):
            raise ValueError("name and file_name must be strings.")
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("limit must be an integer from 1 to 200.")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer.")
        with self._connect() as connection:
            if file_name:
                match = self._find_project_file(connection, file_name)
                if match is not None:
                    file_name = match["file_name"]
            rows = connection.execute(
                "WITH matched AS (SELECT scene_id, name, description, COALESCE(file_name,'') AS file_name, "
                "units, revision, created_at, updated_at FROM _scene_records "
                "WHERE (? = '' OR instr(lower(name), lower(?)) > 0) "
                "AND (? = '' OR file_name = ?)), "
                "page AS (SELECT * FROM matched ORDER BY name COLLATE NOCASE, scene_id LIMIT ? OFFSET ?) "
                "SELECT page.*, stats.total FROM (SELECT COUNT(*) AS total FROM matched) stats "
                "LEFT JOIN page ON 1 = 1 ORDER BY page.name COLLATE NOCASE, page.scene_id",
                (name, name, file_name, file_name, limit, offset),
            ).fetchall()
        total = int(rows[0]["total"]) if rows else 0
        scenes = [{key: row[key] for key in row.keys() if key != "total"}
                  for row in rows if row["scene_id"] is not None]
        return {"scenes": scenes, "total": total, "limit": limit, "offset": offset,
                "truncated": offset + len(scenes) < total}

    def create_scene(self, name: str, units: str = "mm", file_name: str = "",
                     *, description: str = "") -> dict[str, Any]:
        if not isinstance(file_name, str):
            raise ValueError("file_name must be a string.")
        if not isinstance(description, str):
            raise ValueError("description must be a string.")
        units = units.lower().strip()
        if units not in {"mm", "cm", "m", "in", "ft"}:
            raise ValueError("units must be mm, cm, m, in, or ft.")
        scene_id = f"scene_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            selected = self._project_file_reference(connection, file_name)
            connection.execute(
                """
                INSERT INTO scenes(scene_id, name, description, units, revision, created_at, updated_at, file_name)
                VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (scene_id, name.strip() or UNTITLED_SCENE, description, units, now, now, selected),
            )
        return self.get_scene(scene_id)

    def update_scene(self, scene_id: str, file_name: str | None = None, *,
                     name: str | None = None, description: str | None = None) -> dict[str, Any]:
        for field, value in (("name", name), ("description", description), ("file_name", file_name)):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{field} must be a string.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT name, description, file_name FROM scenes WHERE scene_id = ?",
                                     (scene_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown scene_id: {scene_id}")
            selected = {
                "name": row["name"] if name is None else name.strip() or UNTITLED_SCENE,
                "description": row["description"] if description is None else description,
                "file_name": row["file_name"] if file_name is None else self._project_file_reference(connection, file_name),
            }
            patch = {key: value for key, value in selected.items() if value != row[key]}
            if patch:
                connection.execute("UPDATE scenes SET name=:name, description=:description, file_name=:file_name "
                                   "WHERE scene_id=:scene_id", dict(selected, scene_id=scene_id))
                if "file_name" in patch and patch["file_name"] is None:
                    patch["file_name"] = ""
                self._record_revision(connection, scene_id, "update_scene", patch)
        return self.get_scene(scene_id)


    def get_scene(self, scene_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            connection.execute("BEGIN")
            scene = connection.execute("SELECT * FROM _scene_records WHERE scene_id = ?", (scene_id,)).fetchone()
            if not scene:
                return None
            direct_holons = self._direct_scene_holons(connection, scene_id)
            component_count = connection.execute(
                "SELECT COUNT(*) FROM _scene_component_refs WHERE scene_id = ?", (scene_id,)
            ).fetchone()[0]
            object_count = connection.execute("""
                WITH RECURSIVE linked(component_id) AS (
                    SELECT component_id FROM _scene_component_refs WHERE scene_id = ? UNION
                    SELECT c.component_id FROM _component_records c JOIN linked p ON c.parent_component_id=p.component_id)
                SELECT COALESCE(SUM(c.object_count),0) FROM _component_records c JOIN linked l ON l.component_id=c.component_id
                WHERE c.availability='present'
            """, (scene_id,)).fetchone()[0]
            direct_count = connection.execute("SELECT COUNT(*) FROM scene_object_membership WHERE scene_id=? AND included=1", (scene_id,)).fetchone()[0]
            has_overrides = connection.execute("SELECT 1 FROM scene_object_membership WHERE scene_id=? LIMIT 1", (scene_id,)).fetchone() is not None
        return dict(scene_id=scene['scene_id'], name=scene['name'], description=scene['description'],
                    file_name=scene['file_name'] or "",
                    units=scene['units'],revision=int(scene['revision']),components=component_count,
                    objects=None if has_overrides else object_count, direct_objects=direct_count,
                    direct_holons=direct_holons, live_verified=False,updated_at=scene['updated_at'])

    def _scene_group_objects(self, scene_id, model_path='', native_inspect=None):
        """Read members of semantic groups from Rhino; never register individual objects."""
        if not callable(native_inspect):
            raise ValueError('Scene geometry requires a live read-only Rhino observation.')
        with self._connect() as connection:
            connection.execute('BEGIN')
            self._component_scene_ids(connection,[scene_id])
            rows = connection.execute("""WITH RECURSIVE linked(component_id) AS (
                SELECT component_id FROM _scene_component_refs WHERE scene_id=? UNION
                SELECT c.component_id FROM _component_records c JOIN linked p ON c.parent_component_id=p.component_id)
                SELECT c.component_id,c.model_path FROM _component_records c JOIN linked l ON l.component_id=c.component_id""",(scene_id,)).fetchall()
            if not rows:
                return []
            if not model_path:
                models={r['model_path'] for r in rows}
                if len(models)!=1:
                    raise ValueError('Scene spans several models; select the saved model to observe.')
                model_path=next(iter(models))
            model_path=self._component_model_path(model_path)
            ids=sorted(r['component_id'] for r in rows if r['model_path']==model_path)
            if not ids:
                return []
            if len(ids)>64:
                raise ValueError('Narrow Scene observation to at most 64 Component registrations.')
            cached = self._components_for_model(connection, model_path)
            seeds=[{k:v for k,v in cached[h].items()
                    if k in {'component_id','rhino_group_id','name','scene_ids','child_component_ids'}} for h in ids]
            reply=self._component_native(native_inspect,dict(type='design_component',action='inspect_many',
                expected_model_path=model_path,component_ids=ids,registrations=seeds))
            if (reply.get('complete') is not True or reply.get('truncated') or reply.get('problems')
                    or self._component_model_path(reply.get('model_path'))!=model_path
                    or not isinstance(reply.get('editing'),dict) or reply['editing'].get('stable') is not True):
                raise ValueError('Scene geometry needs complete stable native observation without unresolved bindings.')
            if not isinstance(reply.get('components'),list):
                raise ValueError('Scene observation must contain Component snapshots.')
            prepared={}
            for raw in reply['components']:
                item=self._component_snapshot(connection,raw,model_path,cached=cached)
                if item['component_id'] in prepared or item['component_id'] not in ids:
                    raise ValueError('Scene observation contains duplicate or out-of-scope Components; align first.')
                prepared[item['component_id']]=item
            if set(prepared)!=set(ids):
                raise ValueError('Scene observation omitted registered Components.')
            self._component_validate_tree(prepared, cached)
            objects={}
            for item in prepared.values():
                for obj in item['objects']:
                    objects[obj['rhino_guid']]=dict(obj,model_path=model_path,live_verified=True)
            return [objects[guid] for guid in sorted(objects)]

    def scene_objects(self, scene_id, model_path='', native_inspect=None, native_objects=None):
        """Read the union of live semantic group members and direct Scene objects."""
        model_path = self._component_model_path(model_path)
        objects = {o['rhino_guid']: o for o in self._scene_group_objects(scene_id, model_path, native_inspect)}
        with self._connect() as connection:
            self._component_scene_ids(connection, [scene_id])
            refs = connection.execute("""SELECT m.rhino_guid, m.included FROM scene_object_membership m
                JOIN _project_file_locations l ON l.file_name=m.file_name
                WHERE m.scene_id=? AND l.model_path=?""", (scene_id, model_path)).fetchall()
        included = [row['rhino_guid'] for row in refs if row['included']]
        excluded = {row['rhino_guid'] for row in refs if not row['included']}
        if callable(native_objects):
            direct, missing = native_objects(model_path, included)
            if missing:
                raise ValueError('Some directly registered Scene objects are absent from the bound document; remove their Scene memberships before retrying.')
            for guid, row in direct.items():
                objects.setdefault(guid, row)
        elif included:
            raise ValueError('Scene direct-object geometry requires a live Rhino observation.')
        return [objects[key] for key in sorted(objects) if key not in excluded]

    def change_scene_objects(self, scene_id, model_path, object_ids, add, native_inspect, native_objects):
        """Apply membership overrides in input order, reporting only 0-based exceptions."""
        if not isinstance(object_ids, list) or len(object_ids) > 4096:
            raise ValueError('object_ids must be an array of at most 4096 GUIDs.')
        model_path = self._component_model_path(model_path)
        valid, failed = [], []
        for index, value in enumerate(object_ids):
            try:
                valid.append((index, self._component_guid(value)))
            except ValueError:
                failed.append(index)
        # Group members are observed live: never infer membership from cached counts.
        group = {o['rhino_guid'] for o in self._scene_group_objects(scene_id, model_path, native_inspect)}
        distinct = list(dict.fromkeys(guid for _, guid in valid))
        already = []
        with self._connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            self._component_scene_ids(connection, [scene_id])
            # Duplicate removal holds the same reservation through native Delete.
            _, missing = native_objects(model_path, distinct if add else [])
            file_row = connection.execute('SELECT file_name FROM _project_file_locations WHERE model_path=?', (model_path,)).fetchone()
            file_name = file_row['file_name'] if file_row else None
            refs = {} if file_name is None else {r['rhino_guid']: bool(r['included']) for r in connection.execute(
                'SELECT rhino_guid,included FROM scene_object_membership WHERE scene_id=? AND file_name=?', (scene_id, file_name))}
            changed = 0
            for index, guid in valid:
                present = refs.get(guid, guid in group)
                if add and present:
                    already.append(index); continue
                if not add and not present:
                    already.append(index); continue
                if add and guid in missing:
                    failed.append(index); continue
                if file_name is None:
                    file_name = self._project_file_reference(connection, model_path=model_path)
                # Store only differences from current group membership.
                if add == (guid in group):
                    connection.execute('DELETE FROM scene_object_membership WHERE scene_id=? AND file_name=? AND rhino_guid=?',
                                       (scene_id, file_name, guid))
                    refs.pop(guid, None)
                else:
                    connection.execute('INSERT OR REPLACE INTO scene_object_membership VALUES(?,?,?,?)',
                                       (scene_id, file_name, guid, int(add)))
                    refs[guid] = add
                changed += 1
            if changed:
                self._record_revision(connection, scene_id, 'add_scene_objects' if add else 'remove_scene_objects', {'changed_count': changed})
        return {'failed_indices': sorted(failed), ('already_present_indices' if add else 'already_absent_indices'): already}

    def _direct_scene_refs(self, connection, model_path, object_ids):
        """Read direct Scene references, excluding negative membership overrides."""
        result = {key: [] for key in object_ids}
        for identity in result:
            rows = connection.execute("""SELECT s.scene_id, s.name FROM scene_object_membership m
                JOIN _project_file_locations l ON l.file_name=m.file_name
                JOIN _scene_records s ON s.scene_id=m.scene_id
                WHERE l.model_path=? AND m.rhino_guid=? AND m.included=1
                ORDER BY s.name COLLATE NOCASE, s.scene_id""", (model_path, identity))
            result[identity] = [dict(row) for row in rows]
        return result

    @contextmanager
    def duplicate_refs(self, model_path, object_ids, operation):
        """Reserve the shared writer through removal and read the current references."""
        model_path = self._component_model_path(model_path)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE" if operation == "remove" else "BEGIN")
            scenes = self._direct_scene_refs(connection, model_path, object_ids)
            components = self._components_for_model(connection, model_path)
            registrations = [{key: record[key] for key in (
                "component_id", "rhino_group_id", "name", "scene_ids", "child_component_ids",
            )} for record in components.values() if record["availability"] != "unregistered"]
            yield scenes, registrations

    def _record_revision(
        self,
        connection: sqlite3.Connection,
        scene_id: str,
        operation: str,
        patch: dict[str, Any],
    ) -> int:
        row = connection.execute(
            "SELECT revision FROM scenes WHERE scene_id = ?",
            (scene_id,),
        ).fetchone()
        if not row:
            raise KeyError(f"Unknown scene_id: {scene_id}")
        revision = int(row["revision"]) + 1
        now = _utc_now()
        connection.execute(
            "UPDATE scenes SET revision = ?, updated_at = ? WHERE scene_id = ?",
            (revision, now, scene_id),
        )
        connection.execute(
            """
            INSERT INTO scene_revisions(scene_id, revision, operation, patch_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (scene_id, revision, operation, _json(patch), now),
        )
        return revision
