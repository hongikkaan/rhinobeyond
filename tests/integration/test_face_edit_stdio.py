"""Planar-face contract over the bound worker's public stdio route."""
import asyncio
import json
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator


TOOL = "model_03-edit_planar_faces"
VALID, STALE = (str(UUID(int=n)) for n in (1, 2))
STALE_REASON = "이전 상태에서 조회한 면을 입력해 이 항목을 적용하지 않았습니다. 조작할 면을 다시 조회하세요."


@pytest.mark.parametrize("route", ["terminal", "beyond_asset_fixture"])
def test_face_edit_stdio(bound_stdio):
    async def scenario():
        async with bound_stdio() as (client, connection):
            tool = next(tool for tool in (await client.list_tools()).tools if tool.name == TOOL)

            edits = [
                {"object_id": VALID, "face_index": 1, "expected_geometry_crc": 123, "translation": [0, 0, 5]},
                {"object_id": STALE, "face_index": 1, "expected_geometry_crc": 611, "translation": [0, 0, 5]},
            ]
            rejected = await client.call_tool(TOOL, {**connection, "edits": edits})
            assert rejected.is_error
            assert json.loads(rejected.structured_content["result"])["error_code"] == "invalid_arguments"

            for stop in (True, False):
                result = await client.call_tool(TOOL, {**connection, "edits": edits, "stop_on_prepare_error": stop})
                assert result.is_error
                serialized = result.structured_content["result"]
                assert serialized == result.content[0].text
                Draft202012Validator(tool.output_schema).validate(result.structured_content)
                body = json.loads(serialized)
                Draft202012Validator(tool.output_schema["properties"]["result"]["contentSchema"]).validate(body)
                assert body["excuted"] == ([] if stop else [VALID])
                assert body["error"]["items"][-1] == {
                    "object_id": STALE, "status": "rejected", "reason": STALE_REASON,
                }
                assert serialized.count(STALE_REASON) == 1

    asyncio.run(scenario())
