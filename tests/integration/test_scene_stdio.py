"""Pass Scene and Holon results directly to the next stdio call."""
import asyncio
import json
import os
import re
from typing import Any
from uuid import UUID

from jsonschema import Draft202012Validator
import pytest

from render_tool_declarations import ROOT, open_stdio, stdio_parameters

SCENE_GROUP_ID = "01020304-0000-0000-0000-000000000005"


def _failure(tool, stage, body):
    # Select diagnostics only. Native messages may contain paths and serialized requests.
    fields = [tool, stage]
    if isinstance(body, dict):
        code = body.get("error_code")
        if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code):
            fields.append(f"error_code={code}")
        message = body.get("message")
        if isinstance(message, str):
            if re.search(r"""(?:^|[\\/'"\s])operation\.json(?=$|['"\s])""", message):
                fields.append("operation.json")
            match = re.search(r"\[WinError ([0-9]{1,5})\]", message)
            if match:
                fields.append(f"WinError {match[1]}")
    pytest.fail(" ".join(fields), pytrace=False)


def test_scene_failure_does_not_print_request():
    with pytest.raises(pytest.fail.Exception) as failure:
        _failure("scene_04-get", "reply", {
            "error_code": "tool_call_failed", "arguments": {"token": "private"},
            "message": r"[WinError 5] 'X:\private\operation.json' token=private",
        })
    assert str(failure.value) == "scene_04-get reply error_code=tool_call_failed operation.json WinError 5"


@pytest.mark.parametrize("route", ["terminal", "beyond"])
def test_scene_and_holon_contract(tmp_path, route):
    async def run():
        parameters = stdio_parameters(route, tmp_path)
        if route == "beyond":
            parameters.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
            parameters.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")
        async with open_stdio(parameters) as (client, _):
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            routing = {}
            if route == "beyond":
                result = await client.call_tool("connect_02-session", {
                    "host_id": "disposable", "model_path": str(tmp_path / "model" / "disposable.3dm"),
                })
                if result.is_error:
                    _failure("connect_02-session", "connect", result.structured_content)
                routing = {"connection_id": result.structured_content["connection_id"]}

            step = 0

            async def call(tool, *, error=False, **arguments):
                nonlocal step
                step += 1
                if tool not in tools:
                    pytest.fail("Unknown scene guide tool", pytrace=False)
                reply = await client.call_tool(tool, {**routing, **arguments})
                result = reply.structured_content
                if reply.is_error != error or reply.content != []:
                    _failure(tool, f"reply-{step}", result)
                if not Draft202012Validator(tools[tool].output_schema).is_valid(result):
                    _failure(tool, f"schema-{step}", result)
                return result

            description = r"Z:\records\gallery"
            meaning = r"Z:\records\access"
            scene = (await call("scene_02-create", name="Gallery", description=description))["scene"]
            scene_id = scene["scene_id"]
            added_group = await call("scene_01-add_objects", scene_id=scene_id, group_ids=[SCENE_GROUP_ID])
            assert added_group["failed_group_indices"] == []
            assert added_group["display_sync"]["status"] == "not_applied"
            assert (await call("scene_04-get", scene_id=scene_id))["scene"]["direct_group_ids"] == [SCENE_GROUP_ID]
            geometry = await call("scene_06-get_objects", scene_id=scene_id, include_ids=True)
            assert [obj["rhino_guid"] for obj in geometry["objects"]] == [SCENE_GROUP_ID]
            edited = await call("scene_12-update", scene_id=scene_id, name="Entry gallery")
            assert edited["scene"]["revision"] > scene["revision"]
            assert edited["display_sync"]["status"] == "not_applied"
            released = await call("scene_10-remove_objects", scene_id=scene_id, group_ids=[SCENE_GROUP_ID])
            assert released["display_sync"]["status"] == "not_applied"
            assert not (await call("scene_04-get", scene_id=scene_id))["scene"]["direct_group_ids"]
            rows = (await call("scene_07-list"))["scenes"]
            assert [(row["name"], row["description"]) for row in rows] == [("Entry gallery", description)]

            upsert, change = "scene_13-upsert_holon", "scene_14-change_holon_membership"
            object_ids = [str(UUID(int=1))]
            rejected = await call(upsert, error=True, name="Bridge", object_ids=object_ids, scene_ids=[scene_id])
            if rejected.get("error_code") != "invalid_arguments":
                _failure(upsert, "invalid-input", rejected)
            registered = await call(upsert, name="Bridge", object_ids=object_ids, meaning=meaning)
            assert registered["display_sync"]["status"] == "not_applied"
            holon_id = registered["holon"]["holon_id"]
            model_root = tmp_path / "model" if route == "beyond" else tmp_path
            writes = model_root / "fixture-membership-calls"
            added = await call(change, scene_id=scene_id, holon_id=holon_id, operation="add")
            assert added["changed"] is True
            assert added["display_sync"]["status"] == "not_applied"
            aligned = await call("scene_11-sync_holon", holon_id=holon_id)
            assert aligned["changed"] == 0 and aligned["display_sync"]["status"] == "not_applied"
            guide = added["next_step_guide"]
            if guide["arguments"] != {**routing, "scene_id": scene_id}:
                _failure(change, "guide", added)
            detail = (await call(guide["tool"], **guide["arguments"]))["scene"]
            assert detail["description"] == description
            assert detail["direct_holons"] == [{"holon_id": holon_id, "name": "Bridge", "meaning": meaning}]
            assert writes.read_bytes() == b"1"
            repeated = await call(change, scene_id=scene_id, holon_id=holon_id, operation="add")
            assert repeated["changed"] is False
            assert (await call("scene_04-get", scene_id=scene_id))["scene"] == detail
            assert writes.read_bytes() == b"10"
            other = (await call("scene_02-create", name="Stair landing"))["scene"]["scene_id"]
            await call(change, scene_id=other, holon_id=holon_id, operation="add")
            focus = await call("scene_03-focus_holons", holon_ids=[holon_id])
            assert focus["failed_stage"] == "zoom_selected" and focus["requires_reconciliation"]
            assert focus["mutation_applied"] is None and focus["focus_observation"]["target_count"] == 1
            assert focus["view_change"] == {"selection_changed": True, "isolated": True, "zoom_selected": None}
            removed = await call(change, scene_id=scene_id, operation="remove",
                                 holon_id=detail["direct_holons"][0]["holon_id"])
            assert removed["changed"] is True
            assert (await call("scene_04-get", scene_id=scene_id))["scene"]["direct_holons"] == []
            assert (await call("scene_04-get", scene_id=other))["scene"]["direct_holons"] == detail["direct_holons"]
            await call(change, scene_id=other, holon_id=holon_id, operation="remove")
            assert (await call("scene_05-get_holon", holon_id=holon_id))["holon"]["meaning"] == meaning

            await call("scene_01-add_objects", scene_id=scene_id, group_ids=[SCENE_GROUP_ID])
            canopy = (await call(upsert, name="Canopy", rhino_group_id=SCENE_GROUP_ID,
                                 object_ids=[SCENE_GROUP_ID]))["holon"]["holon_id"]
            registered = (await call("scene_04-get", scene_id=scene_id))["scene"]
            assert registered["direct_group_ids"] == []
            assert registered["direct_holons"][0]["holon_id"] == canopy

            # Only the private transport fixture simulates Rhino's native Undo/Redo.
            undo = model_root / "fixture-registration-undone"
            undo.touch()
            aligned = await call("scene_11-sync_holon", scene_id=scene_id)
            assert aligned["changed"] == 1 and aligned["display_sync"]["status"] == "not_applied"
            restored = (await call("scene_04-get", scene_id=scene_id))["scene"]
            assert restored["direct_group_ids"] == [SCENE_GROUP_ID] and restored["direct_holons"] == []
            undo.unlink()
            assert (await call("scene_11-sync_holon", scene_id=scene_id))["changed"] == 1
            redone = (await call("scene_04-get", scene_id=scene_id))["scene"]
            assert redone["direct_group_ids"] == [] and redone["direct_holons"] == registered["direct_holons"]

            # Redo an unlink without applying the intermediate registration Redo to the DB.
            await call(change, scene_id=scene_id, operation="remove", holon_id=canopy)
            sync, get_scene = "scene_11-sync_holon", "scene_04-get"
            removal_undo = model_root / "fixture-membership-removal-undone"
            assert (await call(sync, scene_id=scene_id))["changed"] == 0
            removal_undo.touch()
            undo.touch()
            await call(sync, scene_id=scene_id)
            assert (await call(get_scene, scene_id=scene_id))["scene"]["direct_group_ids"] == [SCENE_GROUP_ID]
            undo.unlink()
            removal_undo.unlink()
            await call(sync, scene_id=scene_id)
            unlinked = (await call(get_scene, scene_id=scene_id))["scene"]
            assert unlinked["direct_group_ids"] == unlinked["direct_holons"] == []

            # Sync between the two Undos, with no space yet for the recovered ordinary link.
            removal_undo.touch()
            await call(sync, scene_id=scene_id)
            assert (await call(get_scene, scene_id=scene_id))["scene"]["direct_holons"] == registered["direct_holons"]
            fillers = [str(UUID(int=n)) for n in range(100, 164)]
            assert (await call("scene_01-add_objects", scene_id=scene_id, group_ids=fillers))["failed_group_indices"] == []
            before = (await call(get_scene, scene_id=scene_id))["scene"]
            undo.touch()
            limit = await call(sync, scene_id=scene_id)
            if not (limit.get("status") == "error" and limit.get("error_code") == "scene_group_limit"
                    and limit.get("mutation_applied") is False and scene_id in limit.get("message", "")
                    and str(model_root / "disposable.3dm").lower() in limit["message"].lower()
                    and "inspect_02-get_objects tool" in limit.get("next_action", "")):
                _failure(sync, "group-limit", limit)
            assert (await call(get_scene, scene_id=scene_id))["scene"] == before
            await call("scene_10-remove_objects", scene_id=scene_id, group_ids=fillers[:1])
            await call(sync, scene_id=scene_id)
            at_cap = (await call(get_scene, scene_id=scene_id))["scene"]
            assert set(at_cap["direct_group_ids"]) == {SCENE_GROUP_ID, *fillers[1:]}
            assert (await call(sync, scene_id=scene_id))["changed"] == 0
            assert (await call(get_scene, scene_id=scene_id))["scene"] == at_cap

            # Removing the restored ordinary link still blocks the old registration Redo.
            await call("scene_10-remove_objects", scene_id=scene_id, group_ids=[SCENE_GROUP_ID])
            before = (await call(get_scene, scene_id=scene_id))["scene"]
            undo.unlink()
            conflict = await call(sync, scene_id=scene_id)
            if conflict.get("error_code") != "scene_group_redo_conflict" or conflict.get("mutation_applied") is not False:
                _failure(sync, "redo-conflict", conflict)
            assert (await call(get_scene, scene_id=scene_id))["scene"] == before
            unrelated = await call(sync, holon_id=holon_id)
            assert unrelated["checked"] == 1 and unrelated["changed"] == 0 and unrelated["live_verified"] is True

            repair_scene = (await call("scene_02-create", name="Repair"))["scene"]["scene_id"]
            repair_group = str(UUID(int=200))
            await call("scene_01-add_objects", scene_id=repair_scene, group_ids=[repair_group])
            (model_root / "fixture-scene-repair").write_text(repair_group, encoding="ascii")
            await call(sync, scene_id=repair_scene)
            repaired = (await call(get_scene, scene_id=repair_scene))["scene"]
            assert repaired["direct_group_ids"] == [] and repaired["direct_holons"][0]["holon_id"] == "repair"
            transfer_undo = model_root / "fixture-repair-link-undo"
            registration_undo = model_root / "fixture-repair-registration-undo"
            transfer_undo.touch()
            await call(sync, scene_id=repair_scene)
            registration_undo.touch()
            await call(sync, scene_id=repair_scene)
            restored = (await call(get_scene, scene_id=repair_scene))["scene"]
            assert restored["direct_group_ids"] == [repair_group] and restored["direct_holons"] == []
            registration_undo.unlink()
            await call(sync, scene_id=repair_scene)
            assert (await call(get_scene, scene_id=repair_scene))["scene"]["direct_group_ids"] == [repair_group]
            transfer_undo.unlink()
            await call(sync, scene_id=repair_scene)
            redone = (await call(get_scene, scene_id=repair_scene))["scene"]
            assert redone["direct_group_ids"] == [] and redone["direct_holons"] == repaired["direct_holons"]

            # Add the ordinary group during registration Undo, then move it after registration Redo.
            for intermediate in (False, True):
                hall = (await call("scene_02-create", name=f"Active transfer {intermediate}"))["scene"]["scene_id"]
                group = str(UUID(int=302 if intermediate else 301))
                inputs: dict[str, Any] = dict(name="Active canopy", rhino_group_id=group, object_ids=[group])
                active = (await call(upsert, **inputs))["holon"]["holon_id"]
                active_undo = model_root / "fixture-active-upsert-undo"
                active_undo.write_text(f"{active} registration", encoding="ascii")
                await call("scene_01-add_objects", scene_id=hall, group_ids=[group])
                active_undo.unlink()

                if intermediate:
                    missing_proof = model_root / "fixture-upsert-missing-proof"
                    missing_proof.touch()
                    before = (await call(get_scene, scene_id=hall))["scene"]
                    failed = await call(upsert, holon_id=active, **inputs)
                    if (failed.get("error_code") != "component_reconciliation_required"
                            or not failed.get("requires_reconciliation")):
                        _failure(upsert, "missing-proof", failed)
                    assert before["direct_group_ids"] == [group] and (await call(get_scene, scene_id=hall))["scene"] == before
                    missing_proof.unlink()
                    await call(sync, holon_id=active)
                else:
                    assert (await call(upsert, holon_id=active, **inputs))["holon"]["holon_id"] == active

                moved = (await call(get_scene, scene_id=hall))["scene"]
                assert moved["direct_group_ids"] == [] and [h["holon_id"] for h in moved["direct_holons"]] == [active]
                if intermediate:
                    active_undo.write_text(f"{active} link", encoding="ascii")
                    await call(sync, holon_id=active)
                    undone_link = (await call(get_scene, scene_id=hall))["scene"]
                    assert undone_link["direct_group_ids"] == undone_link["direct_holons"] == []
                active_undo.write_text(f"{active} registration", encoding="ascii")
                await call(sync, scene_id=hall)
                restored = (await call(get_scene, scene_id=hall))["scene"]
                assert restored["direct_group_ids"] == [group] and restored["direct_holons"] == []
                active_undo.write_text(f"{active} link", encoding="ascii")
                await call(sync, scene_id=hall)
                assert (await call(get_scene, scene_id=hall))["scene"]["direct_group_ids"] == [group]
                active_undo.unlink()
                await call(sync, scene_id=hall)
                redone = (await call(get_scene, scene_id=hall))["scene"]
                assert redone["direct_group_ids"] == [] and redone["direct_holons"] == moved["direct_holons"]

                if not intermediate:
                    active_undo.write_text(f"{active} registration", encoding="ascii")
                    await call(sync, scene_id=hall)
                    await call("scene_10-remove_objects", scene_id=hall, group_ids=[group])
                    before = (await call(get_scene, scene_id=hall))["scene"]
                    active_undo.unlink()
                    conflict = await call(sync, scene_id=hall)
                    if conflict.get("error_code") != "scene_group_redo_conflict" or conflict.get("mutation_applied") is not False:
                        _failure(sync, "redo-conflict", conflict)
                    assert (await call(get_scene, scene_id=hall))["scene"] == before

    asyncio.run(run())
