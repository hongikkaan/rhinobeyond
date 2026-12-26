"""Register intersection searches and stateful pair reviews for one connection."""
from typing import Literal

from fastmcp.tools import ToolResult
from pydantic import StrictBool, StrictInt

from rhinobeyond.inspect.object_inputs import DictionaryFilter
from rhinobeyond.intersect.queries import intersections
from rhinobeyond.intersect.workflow import Workflow
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool


def register(mcp, context):
    intersection_workflow = Workflow(context._send_and_receive, lambda: context.retrieval_store)

    @public_tool(mcp, "intersect_01-find", standalone=needs_document, annotations={'readOnlyHint': True, 'destructiveHint': False})
    def get_object_intersections(object_ids: list[str], include_block: StrictBool = False) -> str | ToolResult:
        return intersections(context._send_and_receive, ids=object_ids, include_block=include_block)

    @public_tool(mcp, "intersect_02-resolve", standalone=needs_document)
    def resolve_object_intersection(object_ids: list[str] | None = None, include_block: StrictBool = False,
                                    review_id: str = "", choice: StrictInt | Literal["skip"] | None = None,
                                    user_text: list[dict] | None = None,
                                    user_dictionary: DictionaryFilter | None = None):
        return intersection_workflow.execute(object_ids, include_block, review_id, choice, user_text, user_dictionary)
