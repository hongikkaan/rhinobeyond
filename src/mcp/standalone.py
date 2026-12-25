"""Document admission for tools served without a bound Rhino transport."""
import json

from fastmcp.server.middleware import Middleware
from fastmcp.tools import ToolResult

from almond_mcp.output_contracts import public_tool_contract
from almond_mcp.tool_declarations import public_result
from almond_mcp.tool_response import document_required


def needs_document(_arguments):
    return {**document_required(), "mutation_applied": False, "requires_reconciliation": False,
            "saved": False, "mutation_state": "not_started"}


class StandaloneTools(Middleware):
    def __init__(self, rules):
        self.rules = rules

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        rule = self.rules.get(name)
        error = rule(context.message.arguments or {}) if rule else None
        if error is None:
            return await call_next(context)

        body = public_result(name, error)
        serialized = json.dumps(body, ensure_ascii=False)
        structured = {"result": serialized} if public_tool_contract(name)["wrapped"] else body
        # The camera contract carries its human-readable diagnostic in the text block.
        return ToolResult(content=serialized if "message" in body else error["message"],
                          structured_content=structured, is_error=True)
