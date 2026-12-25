"""Beyond preserves per-target uncertainty when the worker receipt is lost."""
import asyncio
import json
from uuid import UUID

import pytest

import offline_rhino
from offline_rhino import ATTACH, OfflineRhino, broker_for, value


TOOL = "model_03-edit_planar_faces"
OBJECT = str(UUID(int=1))


@pytest.mark.parametrize("object_id, expected_targets", [(OBJECT, [OBJECT]), ("invalid", [])])
def test_face_edit_worker_loss(tmp_path, monkeypatch, object_id, expected_targets):
    catalog = {"tools": [*offline_rhino.CATALOG["tools"], {"name": TOOL, "inputSchema": {"type": "object"}}]}
    monkeypatch.setattr(offline_rhino, "CATALOG", catalog)

    async def scenario():
        target = OfflineRhino(tmp_path / "model", "atrium", pid=2999951)
        async with broker_for(tmp_path / "host", [target]) as broker:
            connection = await value(broker, ATTACH, **target.attach_args)
            attempts = []

            async def drop_receipt(name, arguments):
                attempts.append((name, arguments))
                raise RuntimeError("Lost the worker receipt.")

            monkeypatch.setattr(target.worker, "call", drop_receipt)
            edit = {"object_id": object_id, "face_index": 1, "expected_geometry_crc": 123, "translation": [0, 0, 5]}
            result = await broker.call(TOOL, {
                "connection_id": connection["connection_id"], "edits": [edit], "stop_on_prepare_error": False,
            })

            assert result.is_error
            serialized = result.structured_content["result"]
            assert serialized == result.content[0].text
            body = json.loads(serialized)
            assert body["excuted"] == []
            assert body["error_code"] == "face_edit_unconfirmed"
            assert body["status"] == "error" and body["mutation_state"] == "unknown"
            assert body["requires_reconciliation"]
            error = body["error"]
            assert [item["object_id"] for item in error["items"]] == expected_targets
            assert all(item["status"] == "unknown" for item in error["items"])
            reason = error["items"][0]["reason"] if expected_targets else error["message"]
            assert "Lost the worker receipt." in reason
            assert "다시 조회" in reason
            assert attempts == [(TOOL, {"edits": [edit], "stop_on_prepare_error": False})]

    asyncio.run(scenario())
