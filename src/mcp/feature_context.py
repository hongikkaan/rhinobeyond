"""Explicit dependencies owned by one assembled MCP application."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from rhinobeyond.asset.library_index import AssetLibraryIndexer
    from rhinobeyond.drawing.library import DrawingRecipeIndexer
    from rhinobeyond.asset.exchange_runtime import ExchangeReports
    from rhinobeyond.grasshopper.library import LibraryIndexer
    from rhinobeyond.research.library import ConstructionLibrary, HistoryLibrary
    from rhinobeyond.model.library import MaterialLibrary
    from rhinobeyond.retrieval_store import RhinoBeyondStore


@dataclass(frozen=True)
class FeatureContext:
    _send_and_receive: Callable[..., str] | None
    retrieval_store: RhinoBeyondStore
    LIBRARY_DIR: str
    DRAWING_LIBRARY_DIR: str
    GENERATED_LIBRARY_DIR: str
    DRAFTING_LIBRARY_DIR: str
    CAPSULE_LIBRARY_DIR: str
    indexer: LibraryIndexer
    drawing_asset_indexer: AssetLibraryIndexer
    diagram_asset_indexer: AssetLibraryIndexer
    generated_asset_indexer: AssetLibraryIndexer
    drawing_recipe_indexer: DrawingRecipeIndexer
    material_library: MaterialLibrary
    construction_library: ConstructionLibrary
    history_library: HistoryLibrary
    exchange_reports: Callable[[], ExchangeReports]
    _execute_rhinocode: Callable[..., dict] | None = None
