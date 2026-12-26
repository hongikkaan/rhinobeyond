"""Shared paths and the inspected contract without loading the RhinoBeyond server."""
from __future__ import annotations

import hashlib
import asyncio
from importlib.metadata import version
import json
import sys
from pathlib import Path
import rhinobeyond
from rhinobeyond.asset.category_menu import category_input_schema
from rhinobeyond.modeling_guidance import content_digest as digest, source_files as guide_files

ROOT = Path(__file__).resolve().parent
DOCUMENT_RUNTIME = ROOT.parent
CHECKOUT = ROOT.parents[2]
PACKAGE = Path(rhinobeyond.__file__).parent
# Use the checkout-local interpreter shared with the Bridge runtime.
PYTHON = CHECKOUT / "src/engine/.venv/Scripts/python.exe"
# Keep discovery, leases, and recovery records at their existing location.
DATA = CHECKOUT / "src/beyond/data"
CATALOG = DATA / "tool_catalog.json"
WORKER_STATE_TOOL = "worker_state"
VERSION = "0.2.0"

# The document runtime exposes a flat CLI and worker extension modules.
sys.path.insert(0, str(DOCUMENT_RUNTIME))


def source_paths(engine: Path) -> dict[str, Path]:
    from rhinobeyond.public_names import PUBLIC_TOOL_NAMES

    package = PACKAGE
    paths = {
        "external_worker": ROOT / "external_worker.py",
        "external_execution_recovery": ROOT / "execution_recovery.py",
        "external_execution_invocation": ROOT / "execution_invocation.py",
        "external_session_close": ROOT / "session_close.py",
        "tool_declarations": CHECKOUT / "TOOL-DECLARATIONS-CURRENT.md",
        "project": engine / "project.py",
        "data_transition": engine / "data_transition.py",
        "retained_records": engine / "retained_records.py",
        "session_start": ROOT / "session_start.py",
        "detached_process": ROOT / "detached_process.py",
        "metadata_io": engine / "metadata_io.py",
        "operation_record": engine / "operation_record.py",
        "process_identity": engine / "process_identity.py",
        "entry": engine / "mcp_server.py",
        "document_session": engine / "document_session.py",
        "shared_store": engine / "shared_store.py",
        "native_request": engine / "native_request.py",
        "rhinocode": engine / "rhinocode.py",
        "owned_process": engine / "owned_process.py",
        "rhinocode_python_wrapper": engine / "rhinocode_python.py.txt",
        "rhinocode_csharp_wrapper": engine / "rhinocode_csharp.cs.txt",
        "library_paths": engine / "library_paths.py",
        "desktop_runtime": engine / "desktop_runtime.py",
        "workspace": engine / "workspace.py",
        "storage_cleanup": engine / "storage_cleanup.py",
        "server": Path(rhinobeyond.__file__).with_name("server.py"),
        "public_contract_data": package / "public_contract_data.json",
    }
    covered = set(paths.values())
    # The flat source root also contains tests, launchers and build scripts.
    # Fingerprint executable package sources, not transient runtime data/tests.
    package_sources = list(package.glob("*.py"))
    # connect belongs to the external host. All other categories own MCP sources.
    owners = {name.partition("_")[0] for name in PUBLIC_TOOL_NAMES.values()} - {"connect"}
    owners.add("features")
    ignored = {"tests", "data", "bin", "obj", "build", "dist", "__pycache__", "policy-validation"}
    for root, dirs, files in package.walk():
        dirs[:] = [name for name in dirs if name not in ignored and not name.startswith(".")]
        parts = root.relative_to(package).parts
        if parts and parts[0] in owners:
            package_sources.extend(root / name for name in files
                                   if name.endswith((".py", ".json", ".py.txt", ".cs.txt")))
    for path in sorted(package_sources):
        if path not in covered:
            paths["package/" + path.relative_to(package).as_posix()] = path
    for path in guide_files():
        if path.is_relative_to(package):
            paths["package/" + path.relative_to(package).as_posix()] = path
        elif path.is_relative_to(CHECKOUT / ".agents/skills/rhinobeyond"):
            paths["checkout/" + path.relative_to(CHECKOUT).as_posix()] = path
        else:
            paths["engine/" + path.relative_to(DOCUMENT_RUNTIME).as_posix()] = path
    for path in sorted((package / "profiles").rglob("*.json")):
        paths["package/" + path.relative_to(package).as_posix()] = path
    return paths


def load_catalog() -> dict:
    """Snapshot current source at process startup, without a model runtime import.

    Call before entering the stdio loop. The JSON export is only a developer
    inspection artifact; clients never depend on its freshness or existence.
    """
    from build_catalog import generate
    return asyncio.run(generate())


def check_contract(catalog: dict, engine: Path = DOCUMENT_RUNTIME) -> None:
    for package, expected in catalog["packages"].items():
        actual = version(package)
        if actual != expected:
            raise RuntimeError(f"RhinoBeyond external MCP expects {package} {expected}; installed: {actual}. Recheck compatibility.")
    paths = source_paths(engine)
    if set(paths) != set(catalog["sources"]):
        raise RuntimeError(
            "Tool source inventory changed after this client started. "
            "Do not bypass via ad-hoc subprocess or shell scripts; start a new client session before connecting."
        )
    for name, path in paths.items():
        if digest(path) != catalog["sources"][name]:
            raise RuntimeError(
                f"Tool source {path.name} changed after this client started. "
                "Do not bypass via ad-hoc subprocess or shell scripts; start a new client session before connecting."
            )


def schema_identity(tool: dict) -> dict:
    identity = {key: tool.get(key) for key in ("name", "description", "inputSchema", "outputSchema", "annotations")}
    # Library-backed examples can change while a document worker is running.
    if identity["inputSchema"] is not None:
        identity["inputSchema"] = category_input_schema(tool["name"], identity["inputSchema"])
    return identity


def catalog_identity(catalog: dict) -> str:
    snapshot = json.dumps(catalog, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(snapshot.encode("utf-8")).hexdigest()


def validate_worker_tools(catalog: dict, tools: list[dict]) -> None:
    expected = {t["name"]: schema_identity(t) for t in catalog["tools"]}
    actual = {t["name"]: schema_identity(t) for t in tools if t["name"] != WORKER_STATE_TOOL}
    if expected != actual:
        raise RuntimeError("RhinoBeyond worker tool schemas changed. No modeling request was sent.")
