"""Planar-face batch receipts through the registered MCP tool."""
import json
from types import SimpleNamespace
from uuid import UUID

from fastmcp import FastMCP
import pytest

from rhinobeyond.model import tools


FIRST, SECOND, THIRD = (str(UUID(int=n)) for n in (1, 2, 3))
TOOL = "model_03-edit_planar_faces"
STALE = "이전 상태에서 조회한 면을 입력해 이 항목을 적용하지 않았습니다. 조작할 면을 다시 조회하세요."


def edit(object_id):
    return {"object_id": object_id, "face_index": 1, "expected_geometry_crc": 123, "translation": [0, 0, 5]}


def applied(object_id):
    return {"object_id": object_id, "status": "applied", "edited": True,
            "previous_geometry_crc": 123, "geometry_crc": 456}


def server_for(monkeypatch, tmp_path, response, *, version=2):
    path = str(tmp_path / "Atrium.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", path)
    requests = []

    def bridge(raw, **_options):
        query = json.loads(raw)
        if query["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"face_edit_batch": version}})
        requests.append(query)
        assert query["expected_model_path"] == path
        if isinstance(response, Exception):
            raise response
        return json.dumps(response)

    server = FastMCP("Face editing")
    tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    return server, requests


@pytest.mark.parametrize("stop_on_prepare_error", [True, False])
@pytest.mark.parametrize("count", [1, 32])
def test_valid_edits_are_confirmed_in_both_modes(monkeypatch, tmp_path, call_tool, stop_on_prepare_error, count):
    identities = [str(UUID(int=n)) for n in range(1, count + 1)]
    server, requests = server_for(monkeypatch, tmp_path, {
        "status": "success", "result": {"complete": True, "items": [applied(guid) for guid in identities]},
    })

    reply, body = call_tool(server, TOOL, edits=[edit(guid) for guid in identities],
                            stop_on_prepare_error=stop_on_prepare_error)

    assert not reply.is_error
    assert body["executed"] == identities
    assert "error" not in body
    submitted, = requests
    assert submitted["stop_on_prepare_error"] is stop_on_prepare_error
    assert submitted["edits"] == [edit(guid) for guid in identities]

@pytest.mark.parametrize("stop_on_prepare_error", [True, False])
def test_stale_face_reason_is_bound_to_its_guid(monkeypatch, tmp_path, call_tool, stop_on_prepare_error):
    stale = {"object_id": SECOND, "status": "rejected", "reason": STALE}
    valid = ({"object_id": FIRST, "status": "not_attempted", "reason": "Stopped in preparation."}
             if stop_on_prepare_error else applied(FIRST))
    server, requests = server_for(monkeypatch, tmp_path, {
        "status": "error", "error_code": "face_edit_batch_preparation_failed",
        "result": {"items": [stale, valid]},
    })

    reply, body = call_tool(server, TOOL, edits=[edit(FIRST), edit(SECOND)],
                            stop_on_prepare_error=stop_on_prepare_error)

    assert reply.is_error
    assert body["error_code"] == "face_edit_batch_preparation_failed"
    assert body["executed"] == ([] if stop_on_prepare_error else [FIRST])
    assert body["error"]["items"] == ([valid, stale] if stop_on_prepare_error else [stale])
    assert body["error"]["message"] == "error.items[].reason을 참고하세요."
    assert json.dumps(reply.structured_content, ensure_ascii=False).count(STALE) == 1
    assert len(requests) == 1


def test_wrong_native_guid_does_not_confirm_an_edit(monkeypatch, tmp_path, call_tool):
    server, _ = server_for(monkeypatch, tmp_path, {
        "status": "success", "result": {"items": [applied(FIRST), applied(THIRD)]},
    })
    reply, body = call_tool(server, TOOL, edits=[edit(FIRST), edit(SECOND)], stop_on_prepare_error=False)

    assert reply.is_error
    assert body["executed"] == [FIRST]
    unconfirmed, = body["error"]["items"]
    assert unconfirmed["object_id"] == SECOND
    assert unconfirmed["status"] == "unknown"
    assert body["requires_reconciliation"]


def test_missing_undo_evidence_does_not_confirm_any_edit(monkeypatch, tmp_path, call_tool):
    server, _ = server_for(monkeypatch, tmp_path, {
        "status": "runtime_error", "mutation_state": "unknown", "message": "Undo outcome is unknown.",
        "result": {"items": [applied(FIRST)]},
    })
    reply, body = call_tool(server, TOOL, edits=[edit(FIRST)], stop_on_prepare_error=False)

    assert reply.is_error
    assert body["executed"] == []
    unconfirmed, = body["error"]["items"]
    assert unconfirmed["object_id"] == FIRST and unconfirmed["status"] == "unknown"
    assert "Undo outcome is unknown." in unconfirmed["reason"]
    assert "다시 조회" in unconfirmed["reason"]


def test_legacy_bridge_rejects_either_policy_before_mutation(monkeypatch, tmp_path, call_tool):
    server, requests = server_for(monkeypatch, tmp_path, {}, version=1)
    reply, body = call_tool(server, TOOL, edits=[edit(FIRST)], stop_on_prepare_error=True)

    assert reply.is_error
    assert body["executed"] == []
    pending, = body["error"]["items"]
    assert pending["object_id"] == FIRST and pending["status"] == "not_attempted"
    assert body["error_code"] == "unsupported_face_edit"
    assert requests == []


def test_native_timeout_reports_each_target_and_does_not_replay(monkeypatch, tmp_path, call_tool):
    server, requests = server_for(monkeypatch, tmp_path, TimeoutError("Bridge timeout."))
    reply, body = call_tool(server, TOOL, edits=[edit(FIRST), edit(SECOND)], stop_on_prepare_error=False)

    assert reply.is_error and body["requires_reconciliation"]
    assert body["error_code"] == "face_edit_unconfirmed"
    assert body["executed"] == []
    assert [(item["object_id"], item["status"]) for item in body["error"]["items"]] == [
        (FIRST, "unknown"), (SECOND, "unknown"),
    ]
    assert all("다시 조회" in item["reason"] for item in body["error"]["items"])
    assert len(requests) == 1


@pytest.mark.parametrize("status, reason", [
    ("unknown", "CRC read failed."),
    ("failed", "Replace threw an exception."),
])
def test_replace_error_requires_observation(monkeypatch, tmp_path, call_tool, status, reason):
    server, requests = server_for(monkeypatch, tmp_path, {
        "status": "error", "error_code": "face_edit_batch_replace_failed",
        "result": {"items": [{"object_id": FIRST, "status": status, "reason": reason}]},
    })

    reply, body = call_tool(server, TOOL, edits=[edit(FIRST)], stop_on_prepare_error=False)

    assert reply.is_error and body["requires_reconciliation"]
    item, = body["error"]["items"]
    assert item["object_id"] == FIRST and item["status"] == status
    assert reason in item["reason"]
    assert "다시 조회" in item["reason"]
    assert len(requests) == 1


def test_duplicate_targets_are_rejected_with_target_reason(monkeypatch, tmp_path, call_tool):
    server, requests = server_for(monkeypatch, tmp_path, {})

    reply, body = call_tool(server, TOOL, edits=[edit(FIRST), edit(FIRST)], stop_on_prepare_error=False)

    assert reply.is_error and body["error_code"] == "invalid_arguments"
    assert body["executed"] == [] and body["mutation_state"] == "not_started"
    assert body["error"]["message"] == "error.items[].reason을 참고하세요."
    item, = body["error"]["items"]
    assert item["object_id"] == FIRST and item["status"] == "not_attempted"
    assert "distinct object" in item["reason"]
    assert requests == []


def test_invalid_target_reports_request_failure(monkeypatch, tmp_path, call_tool):
    server, requests = server_for(monkeypatch, tmp_path, {})

    reply, body = call_tool(server, TOOL, edits=[edit("invalid")], stop_on_prepare_error=False)

    assert reply.is_error and body["error_code"] == "invalid_arguments"
    assert body["executed"] == [] and body["mutation_state"] == "not_started"
    assert body["error"]["items"] == []
    assert "nonempty object GUID" in body["error"]["message"]
    assert requests == []
