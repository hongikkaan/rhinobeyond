"""Document admission for tools served without a bound Rhino transport."""

from fastmcp.server.middleware import Middleware
from fastmcp.tools import ToolResult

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
        return ToolResult(content=[], structured_content={"message": error["message"], **body}, is_error=True)
