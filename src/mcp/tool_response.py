"""Common response fields and explicit error propagation at the MCP boundary."""

from decimal import Decimal, InvalidOperation
from functools import lru_cache, wraps
import json


_EXECUTED = "executed"
RESPONSE_STRUCTURED_ONLY = "structured_only"
RESPONSE_INCLUDE_TEXT = "include_text"


def validate_response_mode(response_mode: str) -> str:
    if response_mode not in (RESPONSE_STRUCTURED_ONLY, RESPONSE_INCLUDE_TEXT):
        raise ValueError(f"Unsupported response_mode: {response_mode!r}")
    return response_mode


def _json_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Ambiguous JSON keys")
    return fields


def _json_object(text):
    # Tagged numbers match 1 and 1.0, but not true, without rounding long decimals.
    def number(raw):
        value = Decimal(raw)
        if not value.is_finite():
            raise ValueError("Non-JSON number")
        return (value,)

    try:
        value = json.loads(text, parse_int=number, parse_float=number, parse_constant=number,
                           object_pairs_hook=_json_fields)
    except (ValueError, InvalidOperation, RecursionError):
        return None
    return value if isinstance(value, (dict, list)) else None


def without_duplicate_text(result):
    """Keep binary evidence and unique text, even when the result is an error."""
    structured = result.structured_content
    if structured is None or not result.content:
        return result
    body = _json_object(json.dumps(structured, ensure_ascii=False))
    if body is None:
        return result
    content = []
    for block in result.content:
        if block.type == "text" and block.annotations is None and block.meta is None:
            if _json_object(block.text) == body:
                continue
        content.append(block)
    return result.model_copy(update={"content": content})


def format_tool_result(result, *, response_mode: str = RESPONSE_STRUCTURED_ONLY):
    """Adapt MCP ToolResult/CallToolResult content blocks for the target client."""
    validate_response_mode(response_mode)
    if response_mode == RESPONSE_STRUCTURED_ONLY:
        return without_duplicate_text(result)
    structured = result.structured_content
    if structured is None:
        return result
    from mcp.types import TextContent

    deduped = without_duplicate_text(result)
    serialized = json.dumps(structured, ensure_ascii=False)
    content = [TextContent(type="text", text=serialized), *deduped.content]
    return deduped.model_copy(update={"content": content})


def transform_response(result, transform, *, text_transform=None, mark_errors=False):
    """Map a JSON body without changing its public transport or binary evidence.

    Strings inside a structured body are user data. Matching text/structured bodies are mapped
    once, and unrelated text blocks change only when a text mapper is supplied.
    """
    def decode(value):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                return None
        return value if isinstance(value, (dict, list)) else None

    if isinstance(result, (dict, list)):
        return transform(result)
    if isinstance(result, str):
        body = decode(result)
        if body is not None:
            updated = transform(body)
            return result if updated == body else json.dumps(updated, ensure_ascii=False)
        return text_transform(result) if text_transform else result

    from fastmcp.tools import ToolResult
    if not isinstance(result, ToolResult):
        return result
    body = result.structured_content
    structured = body
    source = _json_object(json.dumps(body, ensure_ascii=False)) if result.content else None
    serialized = None
    if body is not None:
        updated = transform(body)
        serialized = json.dumps(updated, ensure_ascii=False)
        structured = updated
    content = []
    for block in result.content:
        if block.type == "text":
            if body is not None and source is not None and _json_object(block.text) == source:
                block = block.model_copy(update={"text": serialized})
            elif text_transform:
                block = block.model_copy(update={"text": text_transform(block.text)})
        content.append(block)
    is_error = result.is_error
    if mark_errors and isinstance(body, dict) and (body.get("status") == "error" or body.get("error")):
        is_error = True
    return result.model_copy(update={"content": content, "structured_content": structured, "is_error": is_error})


def script_result(value):
    """Translate an execution envelope without interpreting its returned data."""
    if isinstance(value, dict) and value.get("status") == "success":
        return {**value, "status": _EXECUTED}
    return value


def error_payload(message: str, *, error_code: str | None = None) -> dict:
    """Build an error envelope without inferring mutation or reconciliation state."""
    result = {"status": "error"}
    if error_code is not None:
        result["error_code"] = error_code
    result["message"] = message
    return result


class DocumentConnectionRequired(Exception):
    """This branch needs a bound sender before it may proceed."""


def document_required():
    return error_payload(
        "Connect the saved Rhino document with RhinoTerminal On, then codex or agy, "
        "or select the open saved document in beyond via connect_01-list_up tool and connect_02-session tool.",
        error_code="document_connection_required",
    )


def wrapped_json_error(serialized: str):
    """Publish the object from a handler's serialized error."""
    from fastmcp.tools import ToolResult

    return ToolResult(content=[], structured_content=json.loads(serialized), is_error=True)


def wrapped_json_result(value):
    """Serialize an observation once and classify its explicit status."""
    serialized = json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict) and value.get("status") == "error":
        return wrapped_json_error(serialized)
    return serialized


def adapt_tool_result(function, error_mode):
    """Decode handler serialization once, before FastMCP creates wire content."""
    from fastmcp.tools import ToolResult

    @wraps(function)
    def invoke(*args, **kwargs):
        value = function(*args, **kwargs)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return ToolResult(content=[], is_error=True,
                                  structured_content=error_payload(value, error_code="invalid_tool_result"))
        if isinstance(value, dict):
            return ToolResult(content=[], structured_content=value,
                              is_error=error_mode and value.get("status") == "error")
        if isinstance(value, ToolResult):
            return value
        return ToolResult(content=[], is_error=True, structured_content=error_payload(
            "Tool returned a result that was not an object.", error_code="invalid_tool_result"))
    return invoke


@lru_cache(maxsize=None)
def _payload_schema(name):
    from rhinobeyond.output_contracts import public_output_schema
    return public_output_schema(name)


def _project(value, schema):
    """Keep declared fields, descending into records but leaving opaque user JSON intact."""
    from jsonschema import Draft202012Validator

    variants = schema.get("anyOf", schema.get("oneOf", ()))
    if variants:
        for branch in variants:
            if Draft202012Validator(branch).is_valid(value):
                return _project(value, branch)
    if isinstance(value, dict):
        properties = schema.get("properties")
        additional = schema.get("additionalProperties")
        if properties is None:
            if isinstance(additional, dict) and additional:
                return {key: _project(item, additional) for key, item in value.items()}
            return value
        required = schema.get("required", ())
        projected = {}
        for key, item in value.items():
            field = properties.get(key)
            if field is None:
                continue
            if item is None and key not in required and not Draft202012Validator(field).is_valid(None):
                continue
            projected[key] = _project(item, field)
        return projected
    if isinstance(value, list) and schema.get("items"):
        return [_project(item, schema["items"]) for item in value]
    return value


def public_result(name: str, payload: dict) -> dict:
    # Normalize only the tool envelope, before choosing a declared union branch.
    return _project(script_result(payload), _payload_schema(name))


def publish_result(name: str, result, *, response_mode: str):
    """Project a deduplicated result before applying the selected display mode."""
    # Some contracts omit status. Preserve evidence of failure before selecting fields.
    result = transform_response(result, lambda payload: public_result(name, payload),
                                mark_errors=(name.startswith("asset_") or
                                             "status" not in _payload_schema(name).get("properties", {})))
    return format_tool_result(result, response_mode=response_mode)
