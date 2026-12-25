"""Shared public tool declarations and their MCP output envelopes."""

from copy import deepcopy
from functools import cache
from importlib.resources import files
import json


@cache
def packaged_declarations() -> dict:
    resource = files("almond_mcp").joinpath("public_contract_data.json")
    return json.loads(resource.read_text(encoding="utf-8"))



def public_tool_contract(name: str) -> dict:
    """Return a tool's published description, schemas and result transport."""
    contract = packaged_declarations()["tools"][name]
    return {
        "description": contract["description"],
        "input_schema": deepcopy(contract["input_schema"]),
        "output_schema": deepcopy(contract["payload_schema"]),
    }


def public_output_schema(name: str) -> dict:
    """Return the structured result schema for a public or internal name."""
    from almond_mcp.public_names import public_tool_name

    contract = packaged_declarations()["tools"][public_tool_name(name)]
    return deepcopy(contract["payload_schema"])
