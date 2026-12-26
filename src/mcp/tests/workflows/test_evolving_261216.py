import json
import sqlite3
from pathlib import Path

import pytest
from fastmcp import FastMCP

from rhinobeyond.context import policy as context_policy
from rhinobeyond.context import project as context_project
from rhinobeyond.retrieval_store import RhinoBeyondStore
from rhinobeyond.tool_declarations import public_result


def _make_context_server(tmp_path, worksession_files):
    project_root = tmp_path / "proj"
    project_root.mkdir(exist_ok=True)
    model_path = project_root / "Main.3dm"
    model_path.touch()
    store = RhinoBeyondStore(project_root / ".rhinobeyond" / "scene.sqlite3")
    state = {"worksession_files": worksession_files}

    def send(raw):
        request = json.loads(raw)
        assert request["type"] == "get_rhino_context"
        result = {
            "status": "success",
            "document": {"name": "Main.3dm", "path": str(model_path)},
            "warnings": [],
        }
        if state["worksession_files"] is not None:
            result["worksession_files"] = [
                {"file_path": str((project_root / rel).resolve())}
                for rel in state["worksession_files"]
            ]
        return json.dumps(result)

    server = FastMCP("Context B3-1")
    context_project.register(
        server,
        binding_check=lambda: None,
        project_root=str(project_root),
        model_path=str(model_path),
        state_db=str(store.database_path),
        send=send,
        get_store=lambda: store,
        get_selection=lambda: {},
        runtime_info=lambda: {"rhinocode": {}},
    )
    return server, store, state


def test_project_file_required_attachments_and_notes_store_and_migration(tmp_path):
    db_path = tmp_path / "scene.sqlite3"
    store = RhinoBeyondStore(db_path)

    from uuid import UUID

    created = store.upsert_project_file(
        "Tower.3dm",
        description="Main tower",
        required_attachments=[r"links\Core.3dm", "links/core.3dm", "Site.3dm"],
        notes="Attach core before editing facade",
    )
    created_file_id = created.pop("file_id")
    assert UUID(created_file_id).int != 0
    assert created == {
        "file_name": "Tower.3dm",
        "description": "Main tower",
        "required_attachments": ["links/Core.3dm", "Site.3dm"],
        "notes": "Attach core before editing facade",
    }

    preserved = store.upsert_project_file("tower.3dm", description="Updated description")
    assert preserved.pop("file_id") == created_file_id
    assert preserved == {
        "file_name": "Tower.3dm",
        "description": "Updated description",
        "required_attachments": ["links/Core.3dm", "Site.3dm"],
        "notes": "Attach core before editing facade",
    }

    cleared = store.upsert_project_file("Tower.3dm", required_attachments=[], notes="")
    assert cleared.pop("file_id") == created_file_id
    assert cleared == {
        "file_name": "Tower.3dm",
        "description": "Updated description",
        "required_attachments": [],
        "notes": None,
    }

    with pytest.raises(ValueError, match="required_attachments"):
        store.upsert_project_file("Tower.3dm", required_attachments=[" "])

    # Simulate an older DB whose project_files lacks required_attachments_json and notes.
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("CREATE TABLE _old_pf(file_name TEXT PRIMARY KEY NOT NULL COLLATE NOCASE, description TEXT, registered INTEGER NOT NULL)")
        conn.execute("INSERT INTO _old_pf SELECT file_name, description, registered FROM project_files")
        conn.execute("DROP TABLE project_files")
        conn.execute("ALTER TABLE _old_pf RENAME TO project_files")
        conn.commit()

    migrated = RhinoBeyondStore(db_path)
    assert migrated.list_project_files()["files"] == [{
        "file_name": "Tower.3dm",
        "description": "Updated description",
        "required_attachments": [],
        "notes": None,
    }]


def test_context_get_project_info_reports_missing_required_attachments(tmp_path, call_tool):
    server, _, state = _make_context_server(tmp_path, ["links/Structure.3dm"])

    _, upserted = call_tool(
        server,
        "context_05-upsert_project_file",
        file_name="Main.3dm",
        description="Primary shell",
        required_attachments=["Structure.3dm", "links/Facade.3dm"],
        notes="Check structural axes first",
    )
    from uuid import UUID

    upserted_file_id = upserted.pop("file_id")
    assert UUID(upserted_file_id).int != 0
    assert upserted == {
        "status": "executed",
        "file_name": "Main.3dm",
        "description": "Primary shell",
        "required_attachments": ["Structure.3dm", "links/Facade.3dm"],
        "notes": "Check structural axes first",
    }

    _, missing_info = call_tool(server, "context_04-get_project_info", option=["project"])
    assert missing_info["project"]["missing_required_attachments"] == ["links/Facade.3dm"]
    assert any("missing_required_attachments:" in w and "links/Facade.3dm" in w for w in missing_info["warnings"])
    assert "context_06-attach_references tool" in missing_info["next_step_guide"]
    assert public_result("context_04-get_project_info", missing_info)["next_step_guide"] == missing_info["next_step_guide"]

    state["worksession_files"] = ["links/Structure.3dm", "links/Facade.3dm"]
    _, complete_info = call_tool(server, "context_04-get_project_info", option=["project"])
    assert complete_info["project"]["missing_required_attachments"] == []
    assert "warnings" not in complete_info
    assert "next_step_guide" not in complete_info

    state["worksession_files"] = None
    _, unknown_info = call_tool(server, "context_04-get_project_info", option=["project"])
    assert unknown_info["project"]["missing_required_attachments"] is None
    assert any(w.startswith("worksession_files:") for w in unknown_info["warnings"])


def test_basic_policy_includes_one_line_tools_summary_and_lazy_instruction(call_tool):
    instructions = context_policy.startup_instructions()
    assert 'policy="basic"' in instructions and "context_01-get_policy" in instructions
    assert "fundamental" not in instructions and "tools/list" not in instructions

    server = FastMCP("Policy summary")
    context_policy.register(server, None)
    reply, basic = call_tool(server, "context_01-get_policy", policy="basic")
    assert not reply.is_error, basic
    assert basic["selected_policy"] == "basic"
    assert isinstance(basic["tools"], list) and basic["tools"]
    summary = basic["tools_summary"]
    assert set(summary) == set(basic["tools"])
    for name, line in summary.items():
        assert isinstance(line, str) and line
        assert "\n" not in line and "\r" not in line


def test_context_06_attach_references_resolves_required_and_explicit_paths(tmp_path, call_tool):
    project_root = tmp_path / "proj"
    (project_root / "links").mkdir(parents=True)
    (project_root / "(data)").mkdir(parents=True)
    model_path = project_root / "Main.3dm"
    model_path.touch()
    structure = project_root / "links" / "Structure.3dm"
    facade = project_root / "links" / "Facade.3dm"
    site = project_root / "(data)" / "Site.3dm"
    extra = project_root / "links" / "Detail.3dm"
    for f in (structure, facade, site, extra):
        f.write_bytes(b"3dm")

    store = RhinoBeyondStore(project_root / ".rhinobeyond" / "scene.sqlite3")
    store.upsert_project_file(
        "Main.3dm",
        required_attachments=["Structure.3dm", "links/Facade.3dm", "Site.3dm"],
    )

    state = {"worksession_files": [str(structure)], "dispatched": []}

    def send(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            result = {
                "status": "success",
                "document": {"name": "Main.3dm", "path": str(model_path)},
                "warnings": [],
            }
            if "worksession_files" in request["sections"]:
                result["worksession_files"] = [{"file_path": p} for p in state["worksession_files"]]
            return json.dumps(result)
        assert request["type"] == "attach_worksession_references"
        state["dispatched"].append(request)
        attached = []
        missing_on_disk = []
        for p in request["file_paths"]:
            if Path(p).is_file():
                if p not in state["worksession_files"]:
                    state["worksession_files"].append(p)
                attached.append(p)
            else:
                missing_on_disk.append(p)
        return json.dumps({
            "status": "success",
            "attached": attached,
            "already_attached": [],
            "missing_on_disk": missing_on_disk,
            "failed": [],
            "worksession_files": [{"file_path": p} for p in state["worksession_files"]],
        })

    server = FastMCP("Context B3-2")
    context_project.register(
        server,
        binding_check=lambda: None,
        project_root=str(project_root),
        model_path=str(model_path),
        state_db=str(store.database_path),
        send=send,
        get_store=lambda: store,
        get_selection=lambda: {},
        runtime_info=lambda: {"rhinocode": {}},
    )

    # 1. Default attach_missing_required=True attaches only missing required attachments, resolving (data) & relative paths.
    reply, result = call_tool(server, "context_06-attach_references")
    assert not reply.is_error, result
    assert len(state["dispatched"]) == 1
    assert state["dispatched"][0]["expected_model_path"] == str(model_path)
    assert set(result["attached"]) == {"links/Facade.3dm", "(data)/Site.3dm"}
    assert result["missing_required_attachments"] == []
    assert result["missing_on_disk"] == []

    # 2. Calling again with nothing missing returns immediately without dispatching attach_worksession_references.
    reply2, noop = call_tool(server, "context_06-attach_references")
    assert not reply2.is_error, noop
    assert len(state["dispatched"]) == 1
    assert noop["requested_paths"] == [] and noop["attached"] == []
    assert noop["missing_required_attachments"] == []

    # 3. Explicit file_paths with attach_missing_required=False attaches extra and reports missing_on_disk.
    reply3, explicit = call_tool(
        server,
        "context_06-attach_references",
        file_paths=["links/Detail.3dm", "links/Missing.3dm"],
        attach_missing_required=False,
    )
    assert not reply3.is_error, explicit
    assert len(state["dispatched"]) == 2
    assert explicit["attached"] == ["links/Detail.3dm"]
    assert explicit["missing_on_disk"] == ["links/Missing.3dm"]

    # 4. Path traversal and empty input guards return structured errors without dispatching.
    bad_escape, err_escape = call_tool(
        server,
        "context_06-attach_references",
        file_paths=["../outside.3dm"],
        attach_missing_required=False,
    )
    assert bad_escape.is_error and err_escape["error_code"] == "invalid_arguments"

    bad_empty, err_empty = call_tool(
        server,
        "context_06-attach_references",
        attach_missing_required=False,
    )
    assert bad_empty.is_error and err_empty["error_code"] == "invalid_arguments"
    assert len(state["dispatched"]) == 2
