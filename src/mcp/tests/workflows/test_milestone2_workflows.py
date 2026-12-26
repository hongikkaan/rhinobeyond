import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastmcp import FastMCP

from rhinobeyond.drawing import tools as drawing_tools
from rhinobeyond.inspect import tools as inspect_tools
from rhinobeyond.model import tools as model_tools
from rhinobeyond.research.library import ConstructionLibrary
from rhinobeyond.script import tools as script_tools
from rhinobeyond.script.output import STDOUT_COMPACT_THRESHOLD, STDOUT_PREVIEW_CHARS, execution_summary


GUID_1 = str(UUID(int=1))
GUID_2 = str(UUID(int=2))
CLIP_1 = str(UUID(int=10))
LAYOUT_ID = str(UUID(int=20))
DETAIL_ID = str(UUID(int=30))
SYSTEM_ID = "wood-joist-floor"
CONSTRUCTION_MANIFEST = Path(__file__).parents[2] / "profiles" / "construction_system" / "manifest.json"


def _metadata_server(tmp_path, monkeypatch, capabilities=None, native_result=None):
    model_path = str(tmp_path / "Atrium.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model_path)
    calls = []

    def bridge(raw):
        request = json.loads(raw)
        calls.append(request)
        if request["type"] == "get_rhino_context":
            return json.dumps({
                "status": "success",
                "capabilities": capabilities if capabilities is not None else {"object_metadata_edit": 1},
            })
        assert request["type"] == "update_object_metadata"
        assert request["expected_model_path"] == model_path
        return json.dumps(native_result if native_result is not None else {
            "status": "success",
            "result": {
                "applied_guids": request["guids"],
                "changed_guids": request["guids"],
                "cleared_keys": request.get("clear_keys", []),
                "missing_guids": [],
            },
        })

    server = FastMCP("Metadata update workflow")
    model_tools.register(server, SimpleNamespace(
        _send_and_receive=bridge,
        material_library=SimpleNamespace(get=lambda _id: None, materials={}, directory=tmp_path),
        construction_library=ConstructionLibrary(str(CONSTRUCTION_MANIFEST.parent)),
    ))
    return server, calls


def test_update_metadata_sets_and_clears_fields(tmp_path, monkeypatch, call_tool):
    server, calls = _metadata_server(tmp_path, monkeypatch)
    reply, evidence = call_tool(
        server,
        "model_02-update_metadata",
        guids=[GUID_1, GUID_1],
        name="Wall 01",
        floor=["1F", "2F"],
        structural_role="wall",
        category="wall",
        construction_system=SYSTEM_ID,
        construction_detail="",
        clear_keys=["system_id", "systems.name"],
    )

    assert not reply.is_error
    assert evidence["status"] == "executed"
    assert evidence["applied_guids"] == [GUID_1]
    assert evidence["changed_guids"] == [GUID_1]
    assert evidence["cleared_keys"] == ["system_id", "systems.name"]
    assert evidence["missing_guids"] == []
    _, request = calls
    assert request["guids"] == [GUID_1]
    assert request["name"] == "Wall 01"
    assert request["floor"] == ["1F", "2F"]
    assert request["construction_system"] == SYSTEM_ID
    assert request["construction_detail"] == ""
    assert request["clear_keys"] == ["system_id", "systems.name"]


def test_update_metadata_rejects_unknown_system_and_conflicts(tmp_path, monkeypatch, call_tool):
    server, calls = _metadata_server(tmp_path, monkeypatch)

    reply, evidence = call_tool(
        server,
        "model_02-update_metadata",
        guids=[GUID_1],
        construction_system="nonexistent-system",
    )
    assert reply.is_error and evidence["error_code"] == "invalid_arguments"
    assert evidence["mutation_state"] == "not_started"

    reply2, evidence2 = call_tool(
        server,
        "model_02-update_metadata",
        guids=[GUID_1],
        construction_detail="Detail A",
        clear_keys=["construction_detail"],
    )
    assert reply2.is_error and evidence2["error_code"] == "invalid_arguments"

    reply3, evidence3 = call_tool(
        server,
        "model_02-update_metadata",
        guids=[GUID_1],
    )
    assert reply3.is_error and evidence3["error_code"] == "invalid_arguments"
    assert calls == []


def test_update_metadata_partial_missing_and_old_bridge(tmp_path, monkeypatch, call_tool):
    server, calls = _metadata_server(
        tmp_path,
        monkeypatch,
        native_result={
            "status": "success",
            "result": {
                "applied_guids": [GUID_1],
                "changed_guids": [GUID_1],
                "cleared_keys": ["construction_detail"],
                "missing_guids": [GUID_2],
            },
        },
    )
    reply, evidence = call_tool(
        server,
        "model_02-update_metadata",
        guids=[GUID_1, GUID_2],
        clear_keys=["construction_detail"],
    )
    assert not reply.is_error
    assert evidence["status"] == "partial"
    assert evidence["applied_guids"] == [GUID_1]
    assert evidence["missing_guids"] == [GUID_2]
    assert len(calls) == 2

    old_server, old_calls = _metadata_server(tmp_path, monkeypatch, capabilities={})
    old_reply, old_evidence = call_tool(
        old_server,
        "model_02-update_metadata",
        guids=[GUID_1],
        name="",
    )
    assert old_reply.is_error
    assert old_evidence["error_code"] == "unsupported_object_metadata_edit"
    assert old_evidence["mutation_state"] == "not_started"
    assert len(old_calls) == 1


@pytest.mark.parametrize("section", ["layouts", "layout_details"])
def test_inspect_03_layout_details_and_annotation_counts(call_tool, section):
    layout_entry = {
        "id": LAYOUT_ID,
        "name": "A101 Plan",
        "details": [{
            "detail_id": DETAIL_ID,
            "scale": 50.0,
            "projection": "parallel",
            "display_mode": "Pen",
            "locked": True,
            "clipping_plane_ids": [CLIP_1],
            "bounds_mm": [10.0, 10.0, 410.0, 287.0],
            "camera_target": [0.0, 0.0, 0.0],
            "camera_direction": [0.0, 0.0, -1.0],
        }],
        "page_annotation_counts": {"text_count": 3, "dimension_count": 5, "curve_count": 12},
    }

    def bridge(raw):
        request = json.loads(raw)
        assert request["type"] == "get_rhino_context"
        assert request["sections"] == [section]
        return json.dumps({
            "status": "success",
            "capabilities": {"context_sections": 2},
            "warnings": [],
            section: [layout_entry],
        })

    server = FastMCP("Inspect layout details")
    inspect_tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    reply, evidence = call_tool(server, "inspect_03-get_document_context", sections=[section], include_ids=False)
    assert not reply.is_error
    detail = evidence[section][0]["details"][0]
    assert detail["detail_id"] == DETAIL_ID
    if section == "layouts":
        assert "clipping_plane_ids" not in detail
        assert detail["clipping_plane_count"] == 1
    else:
        assert evidence[section] == [layout_entry]
        assert detail["clipping_plane_ids"] == [CLIP_1]


def test_drawing_09_manage_layout_crud_and_validation(tmp_path, monkeypatch, call_tool):
    model_path = str(tmp_path / "Plan.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model_path)
    calls = []

    def bridge(raw):
        request = json.loads(raw)
        calls.append(request)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"layout_management": 1}})
        assert request["type"] == "manage_layout"
        return json.dumps({
            "status": "success",
            "result": {
                "layout_id": LAYOUT_ID,
                "layout_name": request.get("new_name") or request.get("layout_name") or "A101",
                "width_mm": request.get("width_mm") or 420.0,
                "height_mm": request.get("height_mm") or 297.0,
                "orientation": request.get("orientation") or "landscape",
            },
        })

    server = FastMCP("Manage layout")
    drawing_tools.register(server, SimpleNamespace(_send_and_receive=bridge))

    reply, created = call_tool(
        server,
        "drawing_09-manage_layout",
        operation="create",
        layout_name="A101",
        paper_preset="A3",
        orientation="landscape",
    )
    assert not reply.is_error
    assert created == {
        "status": "executed",
        "layout_id": LAYOUT_ID,
        "layout_name": "A101",
        "width_mm": 420.0,
        "height_mm": 297.0,
        "orientation": "landscape",
    }

    bad_reply, bad_ev = call_tool(
        server,
        "drawing_09-manage_layout",
        operation="create",
        layout_name="A102",
        paper_preset="A3",
        width_mm=300,
        height_mm=200,
    )
    assert bad_reply.is_error and bad_ev["error_code"] == "invalid_arguments"

    mismatch_reply, mismatch_ev = call_tool(
        server,
        "drawing_09-manage_layout",
        operation="update",
        layout_id=LAYOUT_ID,
        orientation="portrait",
        width_mm=400,
        height_mm=300,
    )
    assert mismatch_reply.is_error and mismatch_ev["error_code"] == "invalid_arguments"

    del_reply, deleted = call_tool(
        server,
        "drawing_09-manage_layout",
        operation="delete",
        layout_id=LAYOUT_ID,
    )
    assert not del_reply.is_error and deleted["status"] == "executed"
    assert len([c for c in calls if c["type"] == "manage_layout"]) == 2


def test_drawing_10_manage_detail_crud_and_clipping_clear(tmp_path, monkeypatch, call_tool):
    model_path = str(tmp_path / "Plan.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model_path)
    dispatched = []

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"layout_management": 1}})
        dispatched.append(request)
        return json.dumps({
            "status": "success",
            "result": {
                "layout_id": LAYOUT_ID,
                "layout_name": "A101",
                "detail_id": DETAIL_ID,
                "scale": request.get("scale", 50.0),
                "projection": "parallel",
                "display_mode": request.get("display_mode") or "Wireframe",
                "locked": request.get("locked") if "locked" in request else True,
                "clipping_plane_ids": request.get("clipping_plane_ids", []),
                "bounds_mm": request.get("bounds_mm") or [10.0, 10.0, 410.0, 287.0],
                "camera_target": [0.0, 0.0, 0.0],
                "camera_direction": [0.0, 0.0, -1.0],
            },
        })

    server = FastMCP("Manage detail")
    drawing_tools.register(server, SimpleNamespace(_send_and_receive=bridge))

    reply, created = call_tool(
        server,
        "drawing_10-manage_detail",
        operation="create",
        layout_target="A101",
        bounds_mm=[15, 15, 405, 282],
        scale=50,
        named_view="Plan_1F",
        display_mode="Pen",
        clipping_plane_ids=[CLIP_1],
        locked=True,
    )
    assert not reply.is_error
    assert created["status"] == "executed"
    assert created["detail_id"] == DETAIL_ID
    assert created["scale"] == 50.0
    assert created["clipping_plane_ids"] == [CLIP_1]

    # Clear clipping planes with []
    upd_reply, updated = call_tool(
        server,
        "drawing_10-manage_detail",
        operation="update",
        layout_target=LAYOUT_ID,
        detail_id=DETAIL_ID,
        clipping_plane_ids=[],
    )
    assert not upd_reply.is_error
    assert updated["clipping_plane_ids"] == []
    assert dispatched[-1]["clipping_plane_ids"] == []

    # Invalid bounds rejected before bridge call
    before_count = len(dispatched)
    bad_reply, bad_ev = call_tool(
        server,
        "drawing_10-manage_detail",
        operation="create",
        layout_target="A101",
        bounds_mm=[100, 10, 50, 200],
    )
    assert bad_reply.is_error and bad_ev["error_code"] == "invalid_arguments"
    assert len(dispatched) == before_count


def test_drawing_09_and_10_normalize_bridge_runtime_error(tmp_path, monkeypatch, call_tool):
    model_path = str(tmp_path / "Plan.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model_path)

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"layout_management": 1}})
        return json.dumps({
            "status": "runtime_error",
            "message": "Simulated bridge failure",
            "guids": [],
            "error_trace": "System.InvalidOperationException",
        })

    server = FastMCP("Normalize drawing runtime errors")
    drawing_tools.register(server, SimpleNamespace(_send_and_receive=bridge))

    layout_reply, layout_ev = call_tool(
        server,
        "drawing_09-manage_layout",
        operation="create",
        layout_name="A101",
    )
    assert layout_reply.is_error
    assert layout_ev == {
        "status": "error",
        "error_code": "layout_management_error",
        "message": "Simulated bridge failure",
        "mutation_state": "unknown",
    }

    detail_reply, detail_ev = call_tool(
        server,
        "drawing_10-manage_detail",
        operation="create",
        layout_target="A101",
    )
    assert detail_reply.is_error
    assert detail_ev == {
        "status": "error",
        "error_code": "detail_management_error",
        "message": "Simulated bridge failure",
        "mutation_state": "unknown",
    }


def test_worksession_document_switch_rejected_before_rhinocode(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    (tmp_path / "switch.txt").write_text("_-Worksession _Current", encoding="utf-8")
    calls = []

    def run(source, language, timeout):
        calls.append(source)
        return {"status": "executed", "completed": True, "result": {}}

    server = FastMCP("Worksession commands")
    script_tools.register(server, SimpleNamespace(_execute_rhinocode=run))
    for args in ({"script_path": "switch.txt"}, {"script": "_Worksession"},
                 {"script": "! -_WORKSESSION\n_current"}, {"script": "_-Worksession _Open file.rws"},
                 {"script": "_-Worksession _Active file.3dm"}):
        _, body = call_tool(server, "script_02-run_rhino", language="command", **args)
        assert body["error_code"] == "invalid_arguments" and body["mutation_state"] == "not_started"
        assert "context_04-get_project_info tool의 project" in body["message"]
    assert calls == []
    for command in ("_-Worksession _Attach file.3dm _Enter", "_Cancel"):
        call_tool(server, "script_02-run_rhino", language="command", script=command)
    assert calls == ["_-Worksession _Attach file.3dm _Enter", "_Cancel"]


def test_script_02_script_path_and_validation(tmp_path, monkeypatch, call_tool):
    project_root = tmp_path / "project"
    project_root.mkdir()
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(project_root))

    rel_script = project_root / "scripts" / "inspect_model.py"
    rel_script.parent.mkdir()
    rel_script.write_text("result = {'ok': True, 'label': '한글'}", encoding="utf-8")

    outside_script = tmp_path / "outside.py"
    outside_script.write_text("result = 1", encoding="utf-8")

    executed = []

    def fake_execute(source, language, timeout_seconds):
        executed.append((source, language, timeout_seconds))
        return {"status": "executed", "completed": True, "request_id": "a" * 32, "result": {"ok": True}}

    server = FastMCP("Script path workflow")
    script_tools.register(server, SimpleNamespace(_execute_rhinocode=fake_execute))

    reply, body = call_tool(server, "script_02-run_rhino", script_path="scripts/inspect_model.py")
    assert not reply.is_error
    assert body["result"] == {"ok": True}
    assert executed == [("result = {'ok': True, 'label': '한글'}", "python", 60)]

    # Mutually exclusive validation
    _, both = call_tool(server, "script_02-run_rhino", script="result = 1", script_path="scripts/inspect_model.py")
    assert both["error_code"] == "invalid_arguments"
    _, neither = call_tool(server, "script_02-run_rhino")
    assert neither["error_code"] == "invalid_arguments"

    # Rejects path outside project / temp
    allowed_tmp = tmp_path / "allowed_tmp"
    allowed_tmp.mkdir()
    monkeypatch.setenv("TEMP", str(allowed_tmp))
    monkeypatch.setenv("TMP", str(allowed_tmp))
    monkeypatch.setenv("TMPDIR", str(allowed_tmp))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "allowed_local"))
    monkeypatch.setattr(tempfile, "tempdir", None)
    _, escaped = call_tool(server, "script_02-run_rhino", script_path=str(outside_script))
    assert escaped["error_code"] == "invalid_arguments"
    _, traversal = call_tool(server, "script_02-run_rhino", script_path="../outside.py")
    assert traversal["error_code"] == "invalid_arguments"


def test_script_02_script_path_cp949_and_bom_decoding(tmp_path, monkeypatch, call_tool):
    project_root = tmp_path / "project"
    project_root.mkdir()
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(project_root))

    cp949_bytes = "# 오류 확인\nresult = {'label': '완료'}".encode("cp949")
    assert b"\xbf" in cp949_bytes
    cp949_script = project_root / "scripts" / "cp949_script.py"
    cp949_script.parent.mkdir()
    cp949_script.write_bytes(cp949_bytes)

    bom_script = project_root / "scripts" / "bom_script.py"
    bom_script.write_bytes("result = '안녕'".encode("utf-8-sig"))

    bad_script = project_root / "scripts" / "binary.py"
    bad_script.write_bytes(b"\xff\x81\x8d")

    executed = []

    def fake_execute(source, language, timeout_seconds):
        executed.append((source, language, timeout_seconds))
        return {"status": "executed", "completed": True, "request_id": "c" * 32, "result": {"ok": True}}

    server = FastMCP("Script encoding workflow")
    script_tools.register(server, SimpleNamespace(_execute_rhinocode=fake_execute))

    reply, _ = call_tool(server, "script_02-run_rhino", script_path="scripts/cp949_script.py")
    assert not reply.is_error
    assert executed[-1][0] == "# 오류 확인\nresult = {'label': '완료'}"

    reply_bom, _ = call_tool(server, "script_02-run_rhino", script_path="scripts/bom_script.py")
    assert not reply_bom.is_error
    assert executed[-1][0] == "result = '안녕'"

    _, bad_body = call_tool(server, "script_02-run_rhino", script_path="scripts/binary.py")
    assert bad_body["status"] == "error" and bad_body["error_code"] == "invalid_arguments"


def test_script_02_compact_output_and_stdout_threshold(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_ARTIFACT_DIR", "artifacts")
    long_stdout = "LINE-" * 1200  # 6000 chars > STDOUT_COMPACT_THRESHOLD (4096)

    def fake_execute(_source, _language, _timeout):
        return {
            "status": "executed",
            "completed": True,
            "request_id": "b" * 32,
            "mutation_state": "completed",
            "stdout": long_stdout,
            "result": {"count": 42},
        }

    server = FastMCP("Compact output workflow")
    script_tools.register(server, SimpleNamespace(_execute_rhinocode=fake_execute))

    # Auto-compaction when stdout exceeds threshold even with compact_output=False
    reply, auto_body = call_tool(server, "script_02-run_rhino", script="print('lots')")
    assert not reply.is_error
    assert auto_body["truncated"] is True
    assert auto_body["stdout_preview"] == long_stdout[:STDOUT_PREVIEW_CHARS]
    saved_path = tmp_path / auto_body["result_file"]
    assert saved_path.is_file()
    saved_json = json.loads(saved_path.read_text(encoding="utf-8"))
    assert saved_json["stdout"] == long_stdout
    assert saved_json["result"] == {"count": 42}

    # Explicit compact_output=True with existing result_file preserves result_file and compacts large result
    existing_file = str(tmp_path / "artifacts" / "existing.json")
    Path(existing_file).parent.mkdir(parents=True, exist_ok=True)
    Path(existing_file).write_text('{"big": true}', encoding="utf-8")

    def fake_big_result(_source, _language, _timeout):
        return {
            "status": "executed",
            "completed": True,
            "request_id": "c" * 32,
            "result": "X" * (STDOUT_PREVIEW_CHARS + 500),
            "result_file": existing_file,
        }

    server2 = FastMCP("Explicit compact output")
    script_tools.register(server2, SimpleNamespace(_execute_rhinocode=fake_big_result))
    reply2, compact_body = call_tool(server2, "script_02-run_rhino", script="result = 'X' * 1000", compact_output=True)
    assert not reply2.is_error
    assert compact_body["truncated"] is True
    assert compact_body["stdout_preview"] == "X" * STDOUT_PREVIEW_CHARS
    assert compact_body["result_file"] == existing_file
    assert "result" not in compact_body

    # execution_summary keeps stdout_preview, truncated, and result_file
    summary = execution_summary({
        "status": "executed",
        "completed": True,
        "request_id": "d" * 32,
        "stdout": "Z" * (STDOUT_COMPACT_THRESHOLD + 100),
        "result_file": existing_file,
    })
    assert summary["truncated"] is True
    assert summary["stdout_preview"] == "Z" * STDOUT_PREVIEW_CHARS
    assert summary["result_file"] == existing_file
