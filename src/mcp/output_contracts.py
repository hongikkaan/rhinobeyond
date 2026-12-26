"""Shared public tool declarations and their MCP output envelopes."""

from copy import deepcopy
from functools import cache
from importlib.resources import files
import json


@cache
def packaged_declarations() -> dict:
    resource = files("rhinobeyond").joinpath("public_contract_data.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def public_tool_contract(name: str, *, document: bool = False) -> dict:
    """Return a tool's published description, schemas and result transport."""
    contract = packaged_declarations()["tools"][name]
    # The external host routes by connection_id. Neither executable nor inert
    # document handlers receive that argument. Never mutate the shared contract.
    inputs = deepcopy(contract["input_schema"])
    if document and "connection_id" in inputs.get("properties", {}):
        del inputs["properties"]["connection_id"]
        inputs["required"].remove("connection_id")
        if not inputs["required"]:
            del inputs["required"]
    return {
        "description": contract["description"],
        "input_schema": inputs,
        "output_schema": deepcopy(contract["payload_schema"]),
    }


def public_output_schema(name: str) -> dict:
    """Return the structured result schema for a public or internal name."""
    from rhinobeyond.public_names import public_tool_name

    contract = packaged_declarations()["tools"][public_tool_name(name)]
    return deepcopy(contract["payload_schema"])
