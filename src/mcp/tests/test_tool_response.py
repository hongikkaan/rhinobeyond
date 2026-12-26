"""Verify the shared MCP content filter with both server result types."""
import json

from fastmcp.tools import ToolResult
from mcp.types import Annotations, CallToolResult, ImageContent, TextContent
import pytest

from rhinobeyond.tool_response import (RESPONSE_INCLUDE_TEXT, RESPONSE_STRUCTURED_ONLY, adapt_tool_result,
                                      format_tool_result, transform_response, without_duplicate_text)


@pytest.mark.parametrize("result_type", (ToolResult, CallToolResult))
def test_only_matching_json_is_removed(result_type):
    body = '{"status":"error","count":1,"message":"Check the receipt"}'
    structured = json.loads(body)
    duplicate = '{ "count": 1.0, "message": "Check the receipt", "status": "error" }'
    distinct = [
        TextContent(type="text", text=duplicate.replace("1.0", "true")),
        TextContent(type="text", text=duplicate.replace("1.0", "1.00000000000000001")),
        TextContent(type="text", text='{"count":2,' + body[1:]),
        TextContent(type="text", text="Check Rhino before retrying."),
        TextContent(type="text", text=body, annotations=Annotations(audience=["user"])),
    ]
    blocks = [TextContent(type="text", text=duplicate), *distinct]

    result = result_type(content=blocks, structured_content=structured, is_error=True)

    filtered = without_duplicate_text(result)

    assert filtered.content == distinct
    assert filtered.structured_content == structured and filtered.is_error


def test_projection_leaves_distinct_json_and_opaque_result_text():
    text = TextContent(type="text", text='{"status":"success","count":true}')
    source = ToolResult(content=[text], structured_content={"status": "success", "count": 1})
    updated = transform_response(source, lambda body: {**body, "status": "executed"})
    assert without_duplicate_text(updated).content == [text]

    # A real user field called result is not a transport wrapper.
    opaque = ToolResult(content=[text], structured_content={"result": text.text})
    assert without_duplicate_text(opaque).content == [text]


@pytest.mark.parametrize("raw", ("Unreadable reply", "[]", "42"))
def test_bad_handler_result_is_structured_error(raw):
    result = adapt_tool_result(lambda: raw, False)()
    assert result.is_error and result.content == []
    assert result.structured_content["error_code"] == "invalid_tool_result"
    if raw == "Unreadable reply":
        assert result.structured_content["message"] == raw


@pytest.mark.parametrize("result_type", (ToolResult, CallToolResult))
def test_format_tool_result_supports_structured_only_and_include_text(result_type):
    payload = {"targets": [], "note": "한글"}
    encoded = json.dumps(payload, ensure_ascii=False)
    image = ImageContent(type="image", data="AA==", mimeType="image/png")
    duplicate = TextContent(type="text", text=encoded)
    plain = TextContent(type="text", text="plain note")
    structured_only_result = result_type(content=[image], structured_content=payload)
    duplicated_result = result_type(content=[duplicate, image], structured_content=payload)
    plain_only_result = result_type(content=[plain])

    codex_view = format_tool_result(duplicated_result, response_mode=RESPONSE_STRUCTURED_ONLY)
    assert codex_view.content == [image]
    assert codex_view.structured_content == payload

    for sample in (structured_only_result, duplicated_result):
        ag_view = format_tool_result(sample, response_mode=RESPONSE_INCLUDE_TEXT)
        assert ag_view.structured_content == payload
        assert len(ag_view.content) == 2
        assert ag_view.content[0].type == "text"
        assert json.loads(ag_view.content[0].text) == payload
        assert ag_view.content[1] == image

    unstructured = format_tool_result(plain_only_result, response_mode=RESPONSE_INCLUDE_TEXT)
    assert unstructured == plain_only_result

    with pytest.raises(ValueError, match="Unsupported response_mode"):
        format_tool_result(structured_only_result, response_mode="invalid")


@pytest.mark.parametrize("mode", (RESPONSE_STRUCTURED_ONLY, RESPONSE_INCLUDE_TEXT))
def test_asset_error_marked_before_projection_preserves_evidence(mode):
    from rhinobeyond.tool_response import publish_result

    body = {"status": "error", "message": "missing", "error_code": "not_found", "private": 1}
    text = TextContent(type="text", text=json.dumps(body))
    tagged = text.model_copy(update={"meta": {"source": "receipt"}, "annotations": Annotations(audience=["user"])})
    image = ImageContent(type="image", data="AA==", mimeType="image/png")
    result = ToolResult(content=[text, image, tagged], structured_content=body)
    reply = publish_result("asset_00-search_list", without_duplicate_text(result), response_mode=mode)
    assert reply.is_error
    assert reply.structured_content == {"message": "missing", "error_code": "not_found"}
    assert len(reply.content) == (3 if mode == RESPONSE_INCLUDE_TEXT else 2)
    if mode == RESPONSE_INCLUDE_TEXT:
        assert json.loads(reply.content[0].text) == reply.structured_content
    assert reply.content[-2] == image
    assert reply.content[-1].annotations == tagged.annotations and reply.content[-1].meta == tagged.meta
    assert json.loads(reply.content[-1].text) == reply.structured_content
