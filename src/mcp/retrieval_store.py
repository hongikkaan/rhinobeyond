"""Persistent structured retrieval and scene state for RhinoBeyondMCP."""

from __future__ import annotations

from pathlib import Path

# Public compatibility exports retain one exception identity across features.
from rhinobeyond.store_common import (
    RETIRED_LIBRARY_ID, _utc_now, _json, _decode, _NativeRejected,
    ComponentReconciliationError, DrawingSheetReconciliationError,
)


from rhinobeyond.asset.store import AssetsStore
from rhinobeyond.scene.holons import ComponentsStore
from rhinobeyond.drawing.store import DrawingsStore
from rhinobeyond.grasshopper.store import GrasshopperStore
from rhinobeyond.plan.files import ProjectFilesStore
from rhinobeyond.plan.store import PlanningStore
from rhinobeyond.scene.store import ScenesStore
from rhinobeyond.analysis.store import StructureStore
from rhinobeyond.store_database import StoreDatabase


class RhinoBeyondStore(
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
