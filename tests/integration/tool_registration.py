"""List the checkout's executable registrations without reading compiled contracts."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src/mcp"
sys.path[:0] = [str(PACKAGE), str(ROOT / "src/runtime/beyond"), str(ROOT / "src/runtime")]

from almond_mcp.tool_declarations import declaration_sources, inspect_declarations
from beyond_host import MANAGEMENT_TOOLS

if __name__ == "__main__":
    sources = declaration_sources(PACKAGE, document_entry=ROOT / "src/runtime/mcp_server.py")
    document = {item.name: item.node.name for item in inspect_declarations(sources)}
    print(json.dumps({"document": document, "management": MANAGEMENT_TOOLS}))
