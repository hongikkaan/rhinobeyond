"""Persistent structured retrieval and scene state for AlmondMCP."""

from __future__ import annotations

from pathlib import Path

# Public compatibility exports retain one exception identity across features.
from almond_mcp.store_common import (
    RETIRED_LIBRARY_ID, _utc_now, _json, _decode, _NativeRejected,
    ComponentReconciliationError, DrawingSheetReconciliationError,
)


from almond_mcp.asset.store import AssetsStore
from almond_mcp.scene.holons import ComponentsStore
from almond_mcp.drawing.store import DrawingsStore
from almond_mcp.grasshopper.store import GrasshopperStore
from almond_mcp.plan.files import ProjectFilesStore
from almond_mcp.plan.store import PlanningStore
from almond_mcp.scene.store import ScenesStore
from almond_mcp.analysis.store import StructureStore
from almond_mcp.store_database import StoreDatabase


class AlmondStore(
    ScenesStore, ComponentsStore, GrasshopperStore,
    StructureStore, PlanningStore, ProjectFilesStore, DrawingsStore, AssetsStore,
):
    """SQLite-backed asset retrieval, spatial state, and generation plans."""

    def __init__(self, database_path: str | Path):
        self._database = StoreDatabase(database_path)
        self._database.initialize(self)

    @property
    def database_path(self) -> Path:
        return self._database.database_path

    def _connect(self):
        return self._database.connect()
