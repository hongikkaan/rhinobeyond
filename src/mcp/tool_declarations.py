"""Bind static registrations to FastMCP and validate requests before dispatch."""
from __future__ import annotations

from inspect import Parameter, signature

from fastmcp.exceptions import ToolError, ValidationError
from fastmcp.server.middleware import Middleware
from fastmcp.tools import FunctionTool, ToolResult
from jsonschema import Draft202012Validator

from rhinobeyond.output_contracts import public_tool_contract
from rhinobeyond.registration import ToolDeclaration, declaration_sources, inspect_declarations
from rhinobeyond.tool_response import (RESPONSE_STRUCTURED_ONLY, adapt_tool_result, error_payload,
                                      format_tool_result, public_result, publish_result,
                                      validate_response_mode, without_duplicate_text)


_LEGACY_PLAN_REQUEST_TOOLS = frozenset({
    "plan_02-create",
    "plan_05-get",
    "plan_08-list",
    "plan_12-update",
})


class PublicToolBoundary(Middleware):
    """Check wire arguments before the document runtime translates paths or creates files."""

    def __init__(self, *, response_mode: str = RESPONSE_STRUCTURED_ONLY):
        self.response_mode = validate_response_mode(response_mode)
        self.validators = {}
        self.standalone_rules = {}

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        if name not in self.validators:
            return await call_next(context)
        arguments = context.message.arguments
        if (
            name in _LEGACY_PLAN_REQUEST_TOOLS
            and isinstance(arguments, dict)
            and set(arguments) == {"request"}
            and isinstance(arguments["request"], dict)
        ):
            arguments = dict(arguments["request"])
            context = context.copy(
                message=context.message.model_copy(update={"arguments": arguments})
            )
        validator = self.validators[name]
        failure = next(validator.iter_errors(arguments or {}), None)
        if failure:
            body = error_payload(f"{failure.json_path}: {failure.message}", error_code="invalid_arguments")
            if name.startswith("asset_"):
                body = public_result(name, body)
            return format_tool_result(
                ToolResult(content=[], structured_content=body, is_error=True),
                response_mode=self.response_mode,
            )
        try:
            result = without_duplicate_text(await call_next(context))
        except (ToolError, ValidationError, OSError, RuntimeError, ExceptionGroup) as exc:
            # Admission/settlement failures were text-only tool errors. Keep their message and isError.
            code = "invalid_arguments" if isinstance(exc, ValidationError) else "tool_call_failed"
            return format_tool_result(
                ToolResult(content=[], structured_content=error_payload(str(exc), error_code=code), is_error=True),
                response_mode=self.response_mode,
            )
        return publish_result(name, result, response_mode=self.response_mode)


def _register(mcp, name, handler, annotations, *, executable, standalone=None):
    contract = public_tool_contract(name, document=True)
    parameters = contract["input_schema"]
    if executable:
        accepts = signature(handler).parameters
        required = {key for key, param in accepts.items() if param.default is Parameter.empty}
        if accepts.keys() != parameters["properties"].keys() or not required.issubset(parameters.get("required", [])):
            raise ValueError(f"The registered handler signature disagrees with the public declaration for {name}")
    mcp.add_tool(FunctionTool(
        name=name, description=contract["description"], parameters=parameters,
        output_schema=contract["output_schema"], annotations=annotations, fn=handler,
    ))
    if executable:
        boundary = next((item for item in mcp.middleware if isinstance(item, PublicToolBoundary)), None)
        if boundary is None:
            boundary = PublicToolBoundary()
            mcp.add_middleware(boundary)
        boundary.validators[name] = Draft202012Validator(parameters)
        if standalone is not None:
            boundary.standalone_rules[name] = standalone


def public_tool(mcp, name, *, annotations=None, errors=False, standalone=None):
    def register(handler):
        _register(mcp, name, adapt_tool_result(handler, errors), annotations,
                  executable=True, standalone=standalone)
        return handler
    return register


def register_inert_tools(mcp, declarations: tuple[ToolDeclaration, ...]) -> None:
    """Read registration metadata without executing handler source or annotations."""
    def unavailable():
        raise RuntimeError("A tool declaration cannot execute its handler")

    for declaration in declarations:
        _register(mcp, declaration.name, unavailable, declaration.annotations, executable=False)
