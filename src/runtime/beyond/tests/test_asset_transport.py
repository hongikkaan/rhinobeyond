"""A lost worker acknowledgement keeps placement and publication outcomes unresolved."""

import asyncio

from jsonschema import Draft202012Validator
import pytest

from rhinobeyond.output_contracts import public_tool_contract
from execution_invocation import json_result
import offline_rhino
from offline_rhino import ATTACH, OfflineRhino, broker_for, value


@pytest.mark.parametrize(("tool", "code", "applied"), [
    ("asset_02-place", "asset_placement_unconfirmed", "mutation_applied"),
    ("diagram_03-place", "asset_placement_unconfirmed", "mutation_applied"),
    ("asset_03-refresh", "asset_publication_unconfirmed", "registration_applied"),
    ("asset_04-register", "asset_publication_unconfirmed", "registration_applied"),
])
def test_worker_response_loss(tmp_path, monkeypatch, tool, code, applied, lose_worker_receipt):
    contract = public_tool_contract(tool)
    catalog = {"tools": [*offline_rhino.CATALOG["tools"], {"name": tool, "inputSchema": contract["input_schema"]}]}
    monkeypatch.setattr(offline_rhino, "CATALOG", catalog)

    async def scenario():
        target = OfflineRhino(tmp_path / "model", "asset", pid=2999952)
        async with broker_for(tmp_path / "host", [target]) as broker:
            connection = await value(broker, ATTACH, **target.attach_args)
            attempts = lose_worker_receipt(target.worker)
            args = {"asset_id": "fixture"}
            wrapped = tool == "diagram_03-place"
            if tool in {"asset_02-place", "diagram_03-place"}:
                args["space"] = "ModelSpace"
            if tool == "asset_04-register":
                args.update({"name": "Fixture", "source_3dm": "fixture.3dm", "category": "Site"})
            result = await broker.call(tool, {**args, "connection_id": connection["connection_id"]})

            assert result.is_error
            body = result.structured_content
            Draft202012Validator(contract["output_schema"]).validate(body)
            assert result.content == []
            assert body["error_code"] == code and body[applied] is None
            assert body["requires_reconciliation"]
            if tool == "diagram_03-place":
                assert body["mutation_state"] == "unknown" and "Rhino" in body["message"]
            else:
                assert body["next_step_guide"]
            assert attempts == [(tool, args)]

    asyncio.run(scenario())


GUID = "01020304-0000-0000-0000-000000000001"


@pytest.mark.parametrize(("tool", "body"), [
    ("asset_02-place", {"status": "executed", "rhino_guid": GUID, "space": "PageSpace", "layout_id": GUID}),
    ("asset_02-place", {
        "status": "error", "rhino_guid": GUID, "error_code": "asset_placement_unconfirmed",
        "message": "Rhino inserted an object but did not complete placement.", "mutation_state": "partial",
        "mutation_applied": None, "requires_reconciliation": True, "next_step_guide": f"Inspect {GUID}.",
    }),
    ("diagram_03-place", {"status": "executed", "object_guid": GUID, "space": "PageSpace", "layout_id": GUID}),
    ("diagram_03-place", {
        "status": "error", "error_code": "asset_file_missing", "message": "Diagram asset file is missing for fixture.",
        "mutation_state": "not_started", "mutation_applied": False,
    }),
    ("diagram_03-place", {
        "status": "error", "object_guid": GUID, "block_definition": "DRAWING::marker",
        "error_code": "asset_placement_unconfirmed", "message": "Inspect the inserted instance and definition.",
        "mutation_state": "unknown", "mutation_applied": None, "requires_reconciliation": True,
    }),
    ("asset_03-refresh", {"status": "executed", "model_path": "chair.3dm", "package_dir": "drawing"}),
    ("asset_03-refresh", {"status": "error", "error_code": "invalid_arguments", "message": "Provide an asset ID."}),
])
def test_write_receipt_is_preserved_when_connection_cleanup_is_unconfirmed(tmp_path, monkeypatch, tool, body):
    contract = public_tool_contract(tool)
    catalog = {"tools": [*offline_rhino.CATALOG["tools"], {"name": tool, "inputSchema": contract["input_schema"]}]}
    monkeypatch.setattr(offline_rhino, "CATALOG", catalog)
    async def scenario():
        target = OfflineRhino(tmp_path / "model", "asset", pid=2999952)
        async with broker_for(tmp_path / "host", [target]) as broker:
            connection = await value(broker, ATTACH, **target.attach_args)
            conn_id = connection["connection_id"]
            args = {"asset_id": "fixture"}
            if tool in {"asset_02-place", "diagram_03-place"}:
                args.update(space="PageSpace", layout_id=GUID)

            async def acknowledge(name, arguments):
                assert name == tool and arguments == args
                result = json_result(body, tool)
                result.is_error = body["status"] == "error"
                return result

            async def unconfirmed():
                return {"pending": False, "uncertain": True, "native_uncertain": True}

            monkeypatch.setattr(target.worker, "call", acknowledge)
            monkeypatch.setattr(target.worker, "state", unconfirmed)
            result = await broker.call(tool, {"connection_id": conn_id, **args})
            assert result.is_error == (body["status"] == "error")
            payload = result.structured_content
            Draft202012Validator(contract["output_schema"]).validate(payload)
            assert payload == body and result.content == []
            assert broker.connections[conn_id].state == "unconfirmed"

    asyncio.run(scenario())
