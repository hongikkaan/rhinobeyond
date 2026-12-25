import json
import sqlite3
from pathlib import Path

import pytest
from fastmcp import FastMCP

from almond_mcp.context import project as context_project
from almond_mcp.retrieval_store import AlmondStore


def _make_context_server(tmp_path, worksession_files):
    project_root = tmp_path / "proj"
    project_root.mkdir(exist_ok=True)
    model_path = project_root / "Main.3dm"
    model_path.touch()
    store = AlmondStore(project_root / ".almond" / "scene.sqlite3")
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
    store = AlmondStore(db_path)

    created = store.upsert_project_file(
        "Tower.3dm",
        description="Main tower",
        required_attachments=[r"links\Core.3dm", "links/core.3dm", "Site.3dm"],
        notes="Attach core before editing facade",
    )
    assert created == {
        "file_name": "Tower.3dm",
        "description": "Main tower",
        "required_attachments": ["links/Core.3dm", "Site.3dm"],
        "notes": "Attach core before editing facade",
    }

    preserved = store.upsert_project_file("tower.3dm", description="Updated description")
    assert preserved == {
        "file_name": "Tower.3dm",
        "description": "Updated description",
        "required_attachments": ["links/Core.3dm", "Site.3dm"],
        "notes": "Attach core before editing facade",
    }

    cleared = store.upsert_project_file("Tower.3dm", required_attachments=[], notes="")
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

    migrated = AlmondStore(db_path)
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

    state["worksession_files"] = ["links/Structure.3dm", "links/Facade.3dm"]
    _, complete_info = call_tool(server, "context_04-get_project_info", option=["project"])
    assert complete_info["project"]["missing_required_attachments"] == []
    assert "warnings" not in complete_info

    state["worksession_files"] = None
    _, unknown_info = call_tool(server, "context_04-get_project_info", option=["project"])
    assert unknown_info["project"]["missing_required_attachments"] is None
    assert any(w.startswith("worksession_files:") for w in unknown_info["warnings"])
