"""Compatibility shim delegating to rhinobeyond.judge.opengateway_decisions."""
from importlib import import_module
from pathlib import Path
import sys

_MCP = str(Path(__file__).resolve().parents[1] / "mcp")
if _MCP not in sys.path:
    sys.path.insert(0, _MCP)

sys.modules[__name__] = import_module("rhinobeyond.judge.opengateway_decisions")
