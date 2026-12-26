"""Resolve RhinoBeyond's library, capsule, and state locations.

Resolution order for library directories (checkout drawing recipes also
replace the legacy per-user default when inherited as an explicit path):

1. the explicit ``RHINO_MCP_*`` environment variable;
2. the matching library directory under ``asset/`` in the development checkout;
3. the per-user data directory (``%LOCALAPPDATA%\\RhinoBeyond`` on Windows),
   scaffolded on first use from the manifests bundled inside the wheel.

Third-party downloaded geometry is never bundled. The generated library
is bundled in full, and scaffolded into a versioned directory so upgrades
cannot reuse an old manifest or overwrite a user's previous asset pack.
"""
from __future__ import annotations

from enum import Enum, auto
import os
import shutil
import sys
from importlib import resources
from pathlib import Path
from rhinobeyond import __version__
from rhinobeyond.asset.user_storage import check_default

APP_NAME = "RhinoBeyond"

# Keep public library names stable for AppData, env overrides, and wheel data.
LIBRARY_DIRS = {
    "RHINO_MCP_LIBRARY_DIR": "Grasshopperfiles",
    "RHINO_MCP_DRAWING_ASSET_DIR": "DrawingAssetfiles",
    "RHINO_MCP_DIAGRAM_ASSET_DIR": "DiagramAssetfiles",
    "RHINO_MCP_GENERATED_ASSET_DIR": "GeneratedAssetfiles",
    "RHINO_MCP_DRAWING_RECIPE_DIR": "DrawingRecipes",
    "RHINO_MCP_DRAFTING_DIR": "Draftingfiles",
    "RHINO_MCP_CAPSULE_DIR": "capsules",
    "RHINO_MCP_MATERIAL_DIR": "Materialfiles",
    "RHINO_MCP_CONSTRUCTION_DIR": "Constructionfiles",
    "RHINO_MCP_HISTORY_DIR": "Historyfiles",
}

REPO_LIBRARY_PATHS = {
    "Grasshopperfiles": "asset/grasshopper/Grasshopperfiles",
    "DrawingAssetfiles": "asset/drawing/DrawingAssetfiles",
    "DiagramAssetfiles": "asset/diagram/DiagramAssetfiles",
    "GeneratedAssetfiles": "asset/models/GeneratedAssetfiles",
    "DrawingRecipes": "asset/drawing/DrawingRecipes",
    "Draftingfiles": "asset/drawing/Draftingfiles",
    "capsules": "asset/capsules",
    "Materialfiles": "src/mcp/profiles/material",
    "Constructionfiles": "src/mcp/profiles/construction_system",
    "Historyfiles": "asset/history/Historyfiles",
}

STATE_DB_ENV = "RHINO_MCP_STATE_DB"
STATE_DB_NAME = "rhinobeyond_state.sqlite3"
DRAWING_RECIPE_ENV = "RHINO_MCP_DRAWING_RECIPE_DIR"


class LibraryAccess(Enum):
    FULL = auto()
    RECOVERY = auto()
    READ_ONLY = auto()


def user_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / APP_NAME


def _repo_dir(name: str) -> Path | None:
    candidate = Path(__file__).resolve().parents[2] / REPO_LIBRARY_PATHS.get(name, name)
    return candidate if candidate.is_dir() else None


def checkout_recipe_dir() -> Path | None:
    """Select checkout recipes unless the caller chose a custom library."""
    name = LIBRARY_DIRS[DRAWING_RECIPE_ENV]
    explicit = os.environ.get(DRAWING_RECIPE_ENV)
    if explicit:
        defaults = {user_data_dir() / name}
        if sys.platform == "win32":
            # A packaged client may virtualize LOCALAPPDATA while forwarding
            # the desktop user's original default directory.
            defaults.add(Path.home() / "AppData" / "Local" / APP_NAME / name)
        if Path(explicit) not in defaults:
            return None
    if not explicit:
        check_default(user_data_dir(), name, DRAWING_RECIPE_ENV)
    return _repo_dir(name)


def _bundled_data(name: str):
    """Return packaged profiles or wheel-bundled assets for initial user data."""
    profiles = {"Materialfiles": "material", "Constructionfiles": "construction_system"}
    package = resources.files("rhinobeyond")
    candidate = (package.joinpath("profiles", profiles[name]) if name in profiles
                 else package.joinpath("data", name))
    return candidate if candidate.is_dir() else None


def bundled_library(env_var: str):
    """Find the checkout or wheel copy independently of library overrides."""
    name = LIBRARY_DIRS[env_var]
    checkout = _repo_dir(name)
    return checkout if checkout is not None else _bundled_data(name)


def _copy_missing(source, target: Path, *, skip: frozenset[str] = frozenset()) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for entry in source.iterdir():
        if entry.name in skip:
            continue
        dest = target / entry.name
        if entry.is_dir():
            _copy_missing(entry, dest)
        elif not dest.exists():
            with resources.as_file(entry) as src:
                # Replace atomically; interruption cannot leave half a model.
                import tempfile
                with tempfile.NamedTemporaryFile(dir=target, delete=False) as handle:
                    pending = Path(handle.name)
                try:
                    shutil.copy2(src, pending)
                    os.replace(pending, dest)
                finally:
                    pending.unlink(missing_ok=True)


def _scaffold(name: str, target: Path, access: LibraryAccess) -> None:
    target.mkdir(parents=True, exist_ok=True)
    bundled = _bundled_data(name)
    if bundled is None:
        return
    if name in {"GeneratedAssetfiles", "Draftingfiles"}:
        # fetch-assets stages and validates generated model pairs itself.
        skip = (frozenset({"models"}) if name == "GeneratedAssetfiles" and access is LibraryAccess.RECOVERY
                else frozenset())
        _copy_missing(bundled, target, skip=skip)
        return
    for entry in bundled.iterdir():
        dest = target / entry.name
        if dest.exists():
            continue
        if entry.is_dir():
            with resources.as_file(entry) as src:
                shutil.copytree(src, dest)
        else:
            with resources.as_file(entry) as src:
                shutil.copy2(src, dest)


def resolve_dir(env_var: str, *, access: LibraryAccess = LibraryAccess.FULL) -> str:
    """Resolve a library; full access also scaffolds default user data."""
    name = LIBRARY_DIRS[env_var]
    if env_var == DRAWING_RECIPE_ENV and (recipes := checkout_recipe_dir()):
        return str(recipes)
    explicit = os.environ.get(env_var)
    if explicit:
        return explicit
    check_default(user_data_dir(), name, env_var)
    repo = _repo_dir(name)
    if repo is not None:
        return str(repo)
    target = user_data_dir() / name
    if name in {"GeneratedAssetfiles", "Draftingfiles"}:
        target = target / "releases" / __version__
    if access is not LibraryAccess.READ_ONLY:
        _scaffold(name, target, access)
    return str(target)


def resolve_state_db() -> str:
    explicit = os.environ.get(STATE_DB_ENV)
    if explicit:
        return explicit
    target = user_data_dir()
    check_default(target, STATE_DB_NAME, STATE_DB_ENV)
    target.mkdir(parents=True, exist_ok=True)
    return str(target / STATE_DB_NAME)
