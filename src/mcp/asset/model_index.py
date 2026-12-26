"""One model/2D view with bounded, target-local verification of editable sources."""
from collections import OrderedDict
import math
from pathlib import Path
from threading import RLock
import time
from types import SimpleNamespace

from rhinobeyond.asset.library_index import AssetLibraryIndexer
from rhinobeyond.asset import drafting

_VERIFIED = OrderedDict()
_LOCK = RLock()
_CACHE_SECONDS = 5.0
_MODEL_FORMATS = {".3dm", ".skp", ".glb", ".gltf", ".obj", ".stl", ".ply", ".off",
                  ".fbx", ".3ds", ".3mf", ".dae", ".step", ".stp", ".iges", ".igs"}
_DIMENSION_AXES = ("width", "depth", "height")
_NAME_FIELDS = ("asset_id", "name", "product")
_SEARCH_FIELDS = ("category", "description", "series", "variant", "material_id",
                  "render_material_id", "warehouse_title")


def is_model_source(asset, *, generated=False):
    suffix = Path(asset.get("file", asset.get("_resolved_file", ""))).suffix.lower()
    return generated or suffix in _MODEL_FORMATS or str(asset.get("geometry_mode", "")).lower().startswith("3d")


def display_name(asset: dict) -> str:
    for field in ("name", "product"):
        name = asset.get(field)
        if isinstance(name, str) and name.strip():
            return name.strip()
    return asset["asset_id"]


def display_category(asset: dict) -> str:
    category = asset.get("category")
    return category.strip() if isinstance(category, str) and category.strip() else "other"


def _dimensions(asset):
    """Use registered numeric dimensions. Explicit legacy estimates are provisional."""
    spatial = asset.get("spatial") or {}
    if isinstance(spatial, dict) and (
        spatial.get("bounds_source") == "warehouse_model_estimate"
        or spatial.get("geometry_bounds_status") == "pending_rhino_measurement"
    ):
        return {}
    dimensions = asset.get("dimensions_mm")
    if not isinstance(dimensions, dict):
        return {}

    known = {}
    allow_zero = asset["asset_dimension"] == "2d"
    for axis in _DIMENSION_AXES:
        value = dimensions.get(axis)
        if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
            continue
        if value > 0 or (allow_zero and value == 0):
            known[axis] = value
    return known


def _match_rank(asset, query, terms):
    """Prefer matches in IDs and names, then break ties by ID when paging."""
    primary = " ".join(str(asset.get(key) or "") for key in _NAME_FIELDS).casefold()
    secondary = " ".join(str(asset.get(key) or "") for key in _SEARCH_FIELDS)
    labels = " ".join(
        label for key in ("tags", "drawing_roles")
        for label in (asset.get(key) or ()) if isinstance(label, str)
    )
    searchable = " ".join((primary, secondary.casefold(), labels.casefold()))
    if not all(term in searchable for term in terms):
        return None
    return (-int(bool(query) and query in primary), -sum(term in primary for term in terms))


def _stamp(path):
    stat = path.stat()
    return (str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def verify_model(source, expected_hash, package=None):
    """Verify requested records only; unchanged files reuse a short-lived result."""
    source = Path(source)
    package = Path(package) if package else None
    result = {"model_status": "unverified", "drawing_status": "missing", "drawing_ready": False}
    try:
        if not source.is_file():
            return {**result, "model_status": "missing", "drawing_status": "source_missing"}
        if source.stat().st_size > 100_000_000:
            return {**result, "verification_issue": "source_exceeds_100_MB"}
        watched = [source]
        if package:
            try:
                manifest = drafting.read_package_manifest(package)
                files, _ = drafting.package_inventory(manifest)
            except (OSError, ValueError, KeyError, TypeError):
                return {**result, "drawing_status": "invalid"}
            watched.append(drafting.package_file(package, "drawing.json"))
            for name in files:
                watched.append(drafting.package_file(package, name))
        signature = tuple(_stamp(p) for p in watched)
        key = (str(source.resolve()), expected_hash, str(package.resolve()) if package else "")
        now = time.monotonic()
        with _LOCK:
            cached = _VERIFIED.get(key)
            if cached and now - cached[0] < _CACHE_SECONDS and signature == cached[1]:
                _VERIFIED.move_to_end(key)
                return {**cached[2], "verification_basis": "recent_hashes_unchanged_file_stats"}
        current = drafting.file_sha(source)
        result["model_status"] = "ready" if expected_hash and current == expected_hash.upper() else "needs_refresh" if expected_hash else "unverified"
        if package:
            checked = drafting.audit_package(package, source, source_sha256=current)
            result["drawing_status"] = ("current" if checked["status"] == "success" and checked["source_geometry"] == "source_file_current"
                                       else "stale" if checked["source_geometry"] == "stale" else "invalid")
            result["drawing_ready"] = result["model_status"] == "ready" and result["drawing_status"] == "current"
        if signature != tuple(_stamp(p) for p in watched):
            return {"model_status": "unverified", "drawing_status": "unverified", "drawing_ready": False,
                    "verification_issue": "files_changed_during_check"}
        result["verification_basis"] = "file_hashes"
        with _LOCK:
            _VERIFIED[key] = (now, signature, dict(result))
            _VERIFIED.move_to_end(key)
            while len(_VERIFIED) > 256:
                _VERIFIED.popitem(last=False)
        return result
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"model_status": "unverified", "drawing_status": "unverified", "drawing_ready": False,
                "verification_issue": type(exc).__name__}


class ModelAssetIndex(AssetLibraryIndexer):
    """Join library metadata cheaply and verify a requested item on demand."""

    def __init__(self, drawing, generated):
        self.assets = {}
        for index, legacy in ((generated, True), (drawing, False)):
            for asset_id, original in index.assets.items():
                if not legacy and asset_id in self.assets and not original.get("file_available"):
                    continue
                record = dict(original)
                suffix = Path(record.get("file", record.get("_resolved_file", ""))).suffix.lower()
                model = is_model_source(record, generated=legacy)
                conversion = model and suffix != ".3dm"
                record.update(library_id="model_assets", asset_kind="model" if model else "drawing",
                              asset_dimension="3d" if model else "2d",
                              source_library=original.get("library_id", "generated_assets" if legacy else "drawing_assets"),
                              source_available=bool(original.get("file_available")),
                              model_status="needs_conversion" if conversion else "unverified" if suffix == ".3dm" else "ready" if original.get("file_available") else "missing",
                              drawing_status="missing", drawing_ready=False)
                if hasattr(index, "directory"):
                    record["_library_root"] = str(index.directory)
                if conversion:
                    record.update(file_available=False, source_only=True, conversion_target="3dm")
                self.assets[asset_id] = record

    def get(self, asset_id):
        original = self.assets.get(asset_id)
        if original is None:
            return None
        record = dict(original)
        source = record.get("_resolved_file")
        if not source or record.get("source_only"):
            return record

        source = Path(source)
        record["file_available"] = source.is_file()
        if source.suffix.lower() != ".3dm":
            record["model_status"] = "ready" if record["file_available"] else "missing"
            return record

        package = None
        invalid_package = False
        if record.get("drawing_package") and record.get("_library_root"):
            try:
                package = drafting.package_file(Path(record["_library_root"]), record["drawing_package"])
            except (OSError, TypeError, ValueError):
                invalid_package = True
        expected_hash = record.get("sha256")
        record.update(verify_model(source, expected_hash, package))
        if invalid_package:
            record["drawing_status"] = "invalid"
        if package is not None and expected_hash and record["model_status"] == "unverified":
            # An incomplete package should not prevent checking the model for placement.
            record["model_status"] = verify_model(source, expected_hash)["model_status"]
        if record["model_status"] == "needs_refresh":
            record["next_tool"] = "refresh_asset"
        return record

    def public_record(self, asset):
        record = super().public_record(asset)
        source = asset.get("_resolved_file")
        if source and Path(source).is_absolute():
            record["source_path"] = source
            if not asset.get("source_only"):
                record["model_path"] = source
        return record

    def matching_names(self, name: str) -> list[dict]:
        name = name.strip().casefold()
        return sorted((asset for asset in self.assets.values() if display_name(asset).casefold() == name),
                      key=lambda asset: (asset["asset_id"].casefold(), asset["asset_id"]))

    def search_page(self, *, query="", category="", asset_dimension="all",
                    max_width_mm=0, max_depth_mm=0, max_height_mm=0,
                    limit=10, offset=0):
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("limit must be 1-100 and offset must be a nonnegative integer.")
        maxima = dict(zip(_DIMENSION_AXES, (max_width_mm, max_depth_mm, max_height_mm)))
        if any(value < 0 or not math.isfinite(value) for value in maxima.values()):
            raise ValueError("Maximum dimensions must be finite, nonnegative numbers in millimetres.")
        limits = {axis: value for axis, value in maxima.items() if value > 0}

        category = category.strip().casefold()
        exact = query.strip()
        query = exact.casefold()
        terms = set(query.split())
        if exact and exact not in self.assets:
            exact = min((key for key in self.assets if key.casefold() == query), default="")
        candidates = (self.assets[exact],) if exact else self.assets.values()

        matches = []
        for asset in candidates:
            if category and display_category(asset).casefold() != category:
                continue
            if asset_dimension != "all" and asset["asset_dimension"] != asset_dimension:
                continue
            dimensions = _dimensions(asset)
            if any(axis not in dimensions or dimensions[axis] > bound for axis, bound in limits.items()):
                continue
            rank = _match_rank(asset, query, terms)
            if rank is None:
                continue
            asset_id = asset["asset_id"]
            matches.append((rank, asset_id.casefold(), asset_id))

        matches.sort()
        page = [self.assets[asset_id] for _, _, asset_id in matches[offset:offset + limit]]
        next_offset = offset + len(page) if offset + len(page) < len(matches) else None
        return {"assets": page, "total": len(matches), "next_offset": next_offset}


def for_context(context):
    drawing = context.drawing_asset_indexer
    generated = getattr(context, "generated_asset_indexer", SimpleNamespace(assets={}))
    return ModelAssetIndex(drawing, generated)
