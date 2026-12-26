"""External RhinoBeyond MCP launcher for the editable checkout.

Example (Windows, outside Rhino):
  Normally started by the single top-level start button through codex.ps1.

The loopback endpoint is selected ONLY in this Python process's memory.
Models in one directory share DB. Connection metadata and scratch are separate.
The selected endpoint and managed sender are supplied when the server is built.
"""
from __future__ import annotations

import argparse
import sys
from importlib.metadata import version
from pathlib import Path
from rhinobeyond.plan.workspace import register as register_plan_workspace
from rhinobeyond.script.project import register as register_project_scripts
from rhinobeyond.managed_paths import relative_output
from rhinobeyond.tool_response import RESPONSE_INCLUDE_TEXT, RESPONSE_STRUCTURED_ONLY
from document_session import run_document_session
from project import read_binding, verify_process


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True,
                        help="Extra Rhino bridge port, e.g. 5501 through 5510")
    parser.add_argument("--state-db", type=Path,
                        help="Must match the selected model's .rhinobeyond database")
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--expected-version", help="Require this exact installed rhinobeyond version")
    parser.add_argument("--response-mode", choices=(RESPONSE_STRUCTURED_ONLY, RESPONSE_INCLUDE_TEXT),
                        default=RESPONSE_STRUCTURED_ONLY,
                        help="How MCP tool responses populate content blocks alongside structuredContent")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535 or args.port == 5000:
        parser.error("Choose an unused port from 1024 to 65535, excluding 5000.")
    return args


def main(argv: list[str] | None = None, *, validate_binding=None, configure=None) -> int:
    args = parse_args(argv)
    if args.expected_version is not None:
        installed = version("rhinobeyond")
        if installed != args.expected_version:
            raise RuntimeError(f"Package version mismatch: expected {args.expected_version}, got {installed}.")
    return run_document_session(
        args, register_tools=configure_project_context, validate_binding=validate_binding, configure=configure,
    )


async def configure_project_context(mcp, args, binding, locations, *, sender=None, runtime=None):
    """Register tools that use the current connection's workspace."""
    from rhinobeyond.context import project as project_context

    def verify_current_binding():
        current, _ = read_binding(args.session, args.token)
        if current != binding:
            raise RuntimeError('Connection changed. Exit the client and reconnect with codex or agy.')
        verify_process(current)

    def project_store():
        if runtime is None or runtime.workspace is None:
            return None
        return runtime.workspace.store

    def runtime_info():
        rhinocode = (runtime.rhinocode_availability() if runtime is not None else
                     {"available": False, "languages": [], "message": "RhinoCode runtime is not connected."})
        return {**relative_output({"slot": binding["label"],
                "scratch_root": str(Path(locations["temp"]) / "python"), "python_executable": sys.executable}),
                "rhinocode": rhinocode}

    project_context.register(
        mcp, binding_check=verify_current_binding, project_root=locations["project_dir"],
        model_path=locations["model_path"], state_db=locations["state_db"], send=sender,
        get_store=project_store, get_selection=runtime.current_workspace if runtime is not None else None,
        runtime_info=runtime_info,
    )

    def artifact_directory():
        if runtime.workspace is None:
            raise RuntimeError("The project workspace is not connected.")
        return runtime.workspace.artifact_path(runtime.current_workspace())

    register_project_scripts(
        mcp, execute=runtime.execute_rhinocode if runtime is not None else None,
        artifact_directory=artifact_directory,
        read_execution=runtime.get_rhino_execution if runtime is not None else None,
    )
    register_plan_workspace(mcp, runtime, sender)


if __name__ == "__main__":
    try:
        from desktop_runtime import ensure_desktop_runtime
        ensure_desktop_runtime()
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as exc:
        print("[RhinoBeyondParallel] Startup/runtime error: {0}".format(exc), file=sys.stderr)
        raise SystemExit(1)
