"""Register library and capsule retrieval without executing a definition."""
import json

from pydantic import StrictBool

from rhinobeyond.query_output import (
    query_output, requires_full_evidence, select_fields, validate_field_groups,
)
from rhinobeyond.tool_declarations import public_tool
from .ghx_parser import GHParser


_GROUPS = {
    "ports": {"inputs", "outputs", "input_ports", "output_ports"},
    "definition": {"definition", "definition_file", "metadata", "all_descriptions", "components"},
    "source": {"source", "source_url", "license", "provenance"},
    "paths": {"library_dir", "capsule_library_dir", "file_name", "definition_file"},
    "audit": {"created_at", "updated_at", "audit", "audit_status", "sha256"},
}


def _project(payload: dict, groups: list[str] | None) -> dict:
    if requires_full_evidence(payload):
        return payload
    # Parsed logic is the requested payload, rather than a discovery list.
    core = {"status", "logic_id", "total_entries", "logic_names", "logic_ids", "total", "limit", "offset", "next_offset",
            "capsules", "components", "all_descriptions", "metadata", "file_name"}
    result = select_fields(payload, groups, core, _GROUPS)
    if "capsules" in result:
        result["capsules"] = [select_fields(item, groups,
            {"capsule_id", "title", "name", "capabilities", "capability", "structure_type", "audited", "auditable", "reason"}, _GROUPS)
            for item in result["capsules"]]
    return result


def register(mcp, context):
    @public_tool(mcp, "grasshopper_03-list_library")
    @query_output
    def list_library(field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _GROUPS)
        logic_names = context.indexer.list_ids()
        return json.dumps(_project({
            "library_dir": str(context.LIBRARY_DIR),
            "total_entries": len(logic_names),
            "logic_names": logic_names,
        }, field_groups))

    @public_tool(mcp, "grasshopper_01-get_logic")
    @query_output
    def get_logic_by_id(logic_id: str, include_ids: StrictBool = False, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _GROUPS)
        query_id = logic_id.lower()
        file_map = context.indexer.index.get(query_id)

        if not file_map:
            return json.dumps(_project({"error": "Logic '{0}' not found. Use grasshopper_03-list_library tool to see available IDs.".format(logic_id)}, field_groups))

        # Prioritize GHX > GH > JSON-only
        target_file = file_map.get('ghx') or file_map.get('gh')
        target_json = file_map.get('json')

        # If only a JSON sidecar exists, return it directly
        if target_json and not target_file:
            try:
                with open(target_json, 'r', encoding='utf-8-sig') as f:
                    data = json.load(f)
                return json.dumps(_project({"logic_id": logic_id, "source": target_json, "metadata": data}, field_groups))
            except Exception as e:
                return json.dumps(_project({"error": f"Failed to read JSON sidecar: {e}"}, field_groups))

        # Parse via the binary string extractor
        try:
            parser = GHParser(target_file, capsule_dir=context.CAPSULE_LIBRARY_DIR)
            physics_context = parser.parse()
            return json.dumps(_project(json.loads(physics_context.model_dump_json()), field_groups))
        except Exception as e:
            return json.dumps(_project({"error": f"Failed to parse '{target_file}': {str(e)}"}, field_groups))

    @public_tool(mcp, "grasshopper_02-list_capsules")
    @query_output
    def list_capsules(capability: str = "", audited_only: bool = False, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _GROUPS)
        page = context.retrieval_store.search_capsules(
            capability=capability,
            audited_only=audited_only,
            limit=50,
        )
        return json.dumps(_project({
            "capsule_library_dir": str(context.CAPSULE_LIBRARY_DIR),
            **page,
        }, field_groups))
