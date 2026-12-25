"""Shared paths and the inspected Almond contract. Never imports Almond."""
from __future__ import annotations

import hashlib
import asyncio
from importlib.metadata import version
import json
from pathlib import Path
import almond_mcp
from almond_mcp.features.assets.category_menu import category_input_schema
from almond_mcp.modeling_guidance import content_digest as digest, source_files as guide_files

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT.parent / "mcp" / "runtime"
PACKAGE = Path(almond_mcp.__file__).parent
# Use the checkout-local interpreter shared with the Bridge runtime.
PYTHON = ROOT.parent / "engine" / ".venv" / "Scripts" / "python.exe"
CATALOG = ROOT / "data" / "tool_catalog.json"
WORKER_STATE_TOOL = "worker_state"
VERSION = "0.2.0"


def source_paths(engine: Path) -> dict[str, Path]:
    package = PACKAGE
    paths = {
        "external_worker": ROOT / "external_worker.py",
        "external_execution_recovery": ROOT / "execution_recovery.py",
        "external_execution_invocation": ROOT / "execution_invocation.py",
        "external_session_close": ROOT / "session_close.py",
        "project": engine / "project.py",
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
        "server": Path(almond_mcp.__file__).with_name("server.py"),
        "public_contract_data": package / "public_contract_data.json",
        "retrieval_store": Path(almond_mcp.__file__).with_name("retrieval_store.py"),
        "modeling_policy": package / "features/modeling/modeling_policy.py",
        "modeling_setup": package / "features/modeling/modeling_setup.py",
        "drawing_assets": package / "features/assets/drawing_assets.py",
        "asset_headless_preparation": package / "features/assets/preparation_templates/headless.cs.txt",
        "asset_merge_preparation": package / "features/assets/preparation_templates/merge.py.txt",
        "drafting": package / "features/assets/drafting.py",
        "asset_repository": package / "features/assets/asset_repository.py",
    }
    covered = set(paths.values())
    # The flat source root also contains tests, launchers and build scripts.
    # Fingerprint executable package sources, not transient runtime data/tests.
    package_sources = [*package.glob("*.py"), *(package / "features").rglob("*.py")]
    for path in sorted(package_sources):
        if path not in covered:
            paths["package/" + path.relative_to(package).as_posix()] = path
    notes = [*package.glob("*-explain.md"), *(package / "features").rglob("*-explain.md")]
    for path in sorted(notes):
        paths["package/" + path.relative_to(package).as_posix()] = path
    for path in sorted(engine.glob("*-explain.md")):
        paths["engine/" + path.name] = path
    for path in guide_files():
        paths["package/" + path.relative_to(package).as_posix()] = path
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


def check_contract(catalog: dict, engine: Path = ENGINE) -> None:
    for package, expected in catalog["packages"].items():
        actual = version(package)
        if actual != expected:
            raise RuntimeError(f"Almond external MCP expects {package} {expected}; installed: {actual}. Recheck compatibility.")
    paths = source_paths(engine)
    if set(paths) != set(catalog["sources"]):
        raise RuntimeError("Tool source inventory changed after this client started. Start a new client session before connecting.")
    for name, path in paths.items():
        if digest(path) != catalog["sources"][name]:
            raise RuntimeError(f"Tool source {path.name} changed after this client started. Start a new client session before connecting.")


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
        raise RuntimeError("Almond worker tool schemas changed. No modeling request was sent.")
