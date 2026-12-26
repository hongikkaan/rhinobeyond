"""Standalone RhinoBeyond MCP entry point."""
from rhinobeyond.store_common import (
    ComponentReconciliationError as ComponentReconciliationError,
    DrawingSheetReconciliationError as DrawingSheetReconciliationError,
)


def serve_standalone() -> int:
    from rhinobeyond import paths
    from rhinobeyond.startup import create_server

    library_dirs = {variable: paths.resolve_dir(variable) for variable in paths.LIBRARY_DIRS}
    application = create_server(
        state_db=paths.resolve_state_db(),
        library_dirs=library_dirs,
        send=None,
    )
    application.mcp.run()
    return 0


class _StandaloneEntry:
    def run(self):
        serve_standalone()


mcp = _StandaloneEntry()


if __name__ == "__main__":
    raise SystemExit(serve_standalone())
