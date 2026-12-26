"""List the checkout's executable registrations without reading compiled contracts."""
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src/mcp"
sys.path.insert(0, str(PACKAGE))

from rhinobeyond.registration import declaration_sources, inspect_declarations


def management_tools():
    path = ROOT / "src/runtime/beyond/beyond_host.py"
    assignments = [node.value for node in ast.parse(path.read_bytes(), filename=str(path)).body
                   if isinstance(node, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "MANAGEMENT_TOOLS" for t in node.targets)]
    declaration, = assignments
    tools = ast.literal_eval(declaration)
    if not isinstance(declaration, ast.Dict) or len(tools) != len(declaration.keys):
        raise ValueError("Expected unique management tool names.")
    return tools


if __name__ == "__main__":
    sources = declaration_sources(PACKAGE, document_entry=ROOT / "src/runtime/mcp_server.py")
    document = {item.name: item.operation for item in inspect_declarations(sources)}
    print(json.dumps({"document": document, "management": management_tools()}))
