"""Publish a prepared 3DM and its derived drawings as one versioned library entry."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from math import prod
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4

import numpy as np

from rhinobeyond.asset import drafting, preparation
from rhinobeyond.asset.files import asset_file_lock, write_json
from rhinobeyond.asset._source_publication import PENDING_MANIFEST, PublicationUnconfirmed, publish_revision
from rhinobeyond.asset.library_index import asset_categories


MANIFEST_LOCK = ".register.lock"
MODEL_FILENAME = "model.3dm"
INPUT_FILENAME = "input.3dm"
MAX_MODEL_BYTES = 100_000_000
MM3_PER_M3 = 1_000_000_000


class AssetIdAlreadyExists(ValueError):
    """A registered asset can be replaced only when explicitly requested."""


def _volume_m3(dimensions_mm):
    return prod(dimensions_mm[axis] for axis in ("width", "depth", "height")) / MM3_PER_M3


def _text(value, label, maximum=300):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{label} must contain 1 to {maximum} characters")
    return value.strip()


def _native_triangles(source: Path, model: Path, output: Path, extract):
    input_hash = drafting.file_sha(source)
    result = extract(str(source), str(model), str(output))
    if not isinstance(result, dict) or result.get("status") != "success" or result.get("complete") is not True:
        raise ValueError(f"3DM extraction did not complete: {result}")
    if (Path(result.get("source_path", "")).resolve() != source.resolve() or
            Path(result.get("normalized_path", "")).resolve() != model.resolve() or
            Path(result.get("output_path", "")).resolve() != output.resolve()):
        raise ValueError("Native extraction acknowledged different paths")
    if not model.is_file() or model.stat().st_size > MAX_MODEL_BYTES:
        raise ValueError("Normalized 3DM is missing or exceeds 100 MB")
    published_bytes = model.read_bytes()
    expected = drafting.sha(published_bytes)
    if not output.is_file() or output.stat().st_size > MAX_MODEL_BYTES:
        raise ValueError("Native triangle artifact is missing or exceeds 100 MB")
    data = output.read_bytes()
    if drafting.sha(data) != str(result.get("triangles_sha256", "")).upper():
        raise ValueError("Native triangle artifact checksum differs from acknowledgement")
    artifact = json.loads(data)
    for record in (result, artifact):
        if (record.get("schema") != "rhinobeyond-triangles/v1" or record.get("units") != "mm" or
                record.get("up_axis") != "z" or record.get("origin") not in {"bottom_center", "preserved"} or
                str(record.get("input_sha256", "")).upper() != input_hash or
                str(record.get("source_sha256", "")).upper() != expected):
            raise ValueError("Native extraction identity, units or source checksum is invalid")
    triangles = np.asarray(artifact.get("triangles_mm"), dtype=float)
    if (triangles.ndim != 3 or triangles.shape[1:] != (3, 3) or
            not 0 < len(triangles) <= drafting.MAX_TRIANGLES or
            not np.isfinite(triangles).all() or np.abs(triangles).max() > 1e9):
        raise ValueError("Invalid native triangle geometry")
    low, high = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
    bounds = np.concatenate((low, high))
    for record in (result, artifact):
        actual = np.asarray(record.get("bounds_mm"), dtype=float)
        if (type(record.get("triangle_count")) is not int or record["triangle_count"] != len(triangles) or
                actual.shape != (6,) or not np.allclose(actual, bounds, rtol=1e-10, atol=1e-6)):
            raise ValueError("Native dimensions or triangle count disagree with the artifact")
    if np.any(high - low <= 0) or drafting.file_sha(source) != input_hash:
        raise ValueError("The source is flat, degenerate or changed during extraction")
    return triangles, expected, bounds.tolist(), published_bytes


def register_prepared_3dm(root: Path, *, source_3dm: str, asset_id: str, name: str,
                          category: str, tags: list[str] | None, description: str,
                          source_url: str, replace_existing: bool, extract,
                          preparation_job: str = "", legacy_source: dict | None = None,
                          fallback_categories: tuple[str, ...] = ()) -> dict:
    """Stage all files, then atomically publish one manifest revision under an OS lock."""
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", asset_id) or asset_id in {".", ".."}:
        raise ValueError("asset_id must be a stable 1-100 character identifier")
    name, category = _text(name, "name"), _text(category, "category", 100)
    if not isinstance(description, str) or len(description) > 4000:
        raise ValueError("description must be at most 4000 characters")
    if tags is not None and (not isinstance(tags, list) or len(tags) > 32 or
                             any(not isinstance(t, str) or not t.strip() or len(t) > 80 for t in tags)):
        raise ValueError("Supply at most 32 nonempty tags of at most 80 characters")
    if source_url and (len(source_url) > 2000 or urlsplit(source_url).scheme not in {"http", "https"}):
        raise ValueError("source_url must be an HTTP(S) URL")
    source = Path(source_3dm)
    if not source.is_absolute() or source.suffix.lower() != ".3dm" or not source.is_file():
        raise ValueError("Supply an absolute path to the reviewed, prepared 3DM")
    if source.stat().st_size > MAX_MODEL_BYTES:
        raise ValueError("3DM exceeds 100 MB limit")
    source_data = source.read_bytes()
    if len(source_data) > MAX_MODEL_BYTES:
        raise ValueError("3DM exceeds 100 MB limit")
    input_hash = drafting.sha(source_data)
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "manifest.json"
    with asset_file_lock(root / MANIFEST_LOCK):
        original = manifest_path.read_bytes() if manifest_path.exists() else None
        manifest = json.loads(original.decode("utf-8-sig")) if original else {"library_id": "drawing_assets", "assets": []}
        if manifest.get("library_id", "drawing_assets") != "drawing_assets" or not isinstance(manifest.get("assets"), list):
            raise ValueError("The selected library is not a valid drawing_assets manifest")
        entries = manifest["assets"]
        matches = [i for i, a in enumerate(entries) if a.get("asset_id") == asset_id]
        if len(matches) > 1:
            raise ValueError('The manifest contains duplicate asset IDs; reconcile it first')
        if matches and not replace_existing:
            raise AssetIdAlreadyExists('Asset ID already exists; use replace_existing=true for an explicit new revision')
        categories = (*asset_categories(entries), *fallback_categories)
        category = next((existing for existing in categories if existing.casefold() == category.casefold()), category)
        canonical = None
        canonical_file = Path(MODEL_FILENAME)
        previous_source = None
        previous_hash = None
        if matches and Path(entries[matches[0]].get("file", "")).suffix.lower() == ".3dm":
            canonical_file = Path(entries[matches[0]]["file"])
            canonical = (root / canonical_file).resolve()
            if not canonical.is_relative_to(root) or not canonical.is_file():
                raise ValueError("Existing linked source is missing or outside the library")
            previous_source = canonical.read_bytes()
            previous_hash = drafting.sha(previous_source)
            if previous_hash != entries[matches[0]].get("sha256"):
                raise ValueError("The linked source has unrefreshed edits. Call asset_03-refresh tool before replacing it")
        version = uuid4().hex
        stage = Path(tempfile.mkdtemp(prefix=".register-", dir=root))
        final = root / "registered" / f"{asset_id}-{version}"
        try:
            staged_source = stage / INPUT_FILENAME
            staged_source.write_bytes(source_data)
            model = stage / MODEL_FILENAME
            if previous_source is not None:
                (stage / "previous-source.3dm").write_bytes(previous_source)
            evidence = preparation.copy_registration_evidence(preparation_job, source, stage / "preparation") if preparation_job else None
            if evidence and (evidence["reviewed_asset_id"] != asset_id or evidence["reviewed_name"] != name):
                raise ValueError("Registration identity must match the reviewed preparation")
            if evidence and input_hash != preparation.sha(source):
                raise ValueError("Prepared source changed before publication")
            source_record = {"evidence_status": "prepared_3dm", "original_path": str(source.resolve()),
                             "input_sha256": input_hash,
                             "visual_review": "not_verified_by_registration"}
            if evidence:
                source_record.update(evidence_status="reviewed_preparation", visual_review=evidence["review"],
                    original_path=evidence["original_path"], original_sha256=evidence["original_sha256"],
                    preparation_record="../preparation/job.json", command=evidence["command"],
                    command_applied=evidence["command_applied"])
            triangles, source_hash, bounds, published_bytes = _native_triangles(
                staged_source, model, stage / "triangles.json", extract)
            staged_source.unlink()
            # Keep the exact published bytes even after subsequent edits to the linked file.
            (stage / "published-source.3dm").write_bytes(published_bytes)
            package = drafting.create_package(model, stage / "drawing", asset_id=asset_id, name=name,
                units="mm", up_axis="z", triangles_mm=triangles,
                source_record=source_record, plan_stem=canonical_file.stem)
            check = drafting.audit_package(stage / "drawing", model)
            if check["status"] != "success":
                raise ValueError(f"Derived drawing package did not verify: {check}")
            (stage / "triangles.json").unlink()
            record = dict(entries[matches[0]]) if matches else {}
            prefix = final.relative_to(root).as_posix()
            dimensions_mm = package["manifest"]["source"]["dimensions_mm"]
            record.update(asset_id=asset_id, name=name, product=name, category=category, description=description,
                file=record["file"] if canonical else f"{prefix}/{MODEL_FILENAME}", sha256=source_hash, format="3dm",
                dimensions_mm=dimensions_mm, volume_m3=_volume_m3(dimensions_mm),
                drawing_package=prefix + "/drawing", drawing_roles=["plan"],
                match_status="measured_geometry", schema="rhinobeyond-drawing-asset/v1",
                source={"path": str(source.resolve()), "sha256": input_hash,
                        "registered_at": datetime.now(timezone.utc).isoformat(),
                        "visual_review": source_record["visual_review"]},
                spatial={"bounds_source": "measured_native_mesh", "bounds_mm": bounds,
                         "local_aabb": {"min": bounds[:3], "max": bounds[3:]},
                         "units": "mm", "up_axis": "z", "origin": "preserved"},
                published_source=prefix + "/published-source.3dm")
            if legacy_source:
                record["legacy_source"] = {k: v for k, v in legacy_source.items() if not k.startswith("_")}
                # A GLB conversion carries forward its declared license and provenance.
                license_text = legacy_source.get("license")
                legacy_file = legacy_source.get("file", "")
                if (isinstance(legacy_file, str) and Path(legacy_file).suffix.lower() == ".glb" and
                        isinstance(license_text, str) and license_text.strip()):
                    record.setdefault("license", license_text)
            if canonical:
                record["previous_source"] = {"file": prefix + "/previous-source.3dm", "sha256": previous_hash}
            record.pop("revision_source", None)
            if evidence:
                record["preparation"] = {**evidence, "directory": prefix + "/preparation"}
                record["source"].update(original_path=evidence["original_path"],
                    original_file=prefix + "/preparation/" + evidence["original_file"],
                    original_sha256=evidence["original_sha256"])
            else:
                record.pop("preparation", None)
            record["tags"] = list(dict.fromkeys(t.strip() for t in tags)) if tags is not None else record.get("tags", [])
            if source_url:
                record["warehouse_url"] = source_url
            record.setdefault("license", "Source terms apply; not cleared for redistribution")
            if matches:
                entries[matches[0]] = record
            else:
                entries.append(record)
            write_json(stage / PENDING_MANIFEST, manifest)
            publish_revision(stage, final, manifest_path, original, source=canonical,
                              input_bytes=previous_source, published_bytes=published_bytes)
            return {"status": "executed", "model_path": str(canonical or final / MODEL_FILENAME),
                    "package_dir": str(final / "drawing")}
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def refresh_registered_asset(root: Path, asset_id: str, *, extract) -> dict:
    """Remeasure an edited linked source; atomically advance drawings at the same 3DM path."""
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", asset_id) or asset_id in {".", ".."}:
        raise ValueError("asset_id must be a stable 1-100 character identifier")
    root = Path(root).resolve()
    manifest_path = root / "manifest.json"
    with asset_file_lock(root / MANIFEST_LOCK):
        original = manifest_path.read_bytes()
        manifest = json.loads(original.decode("utf-8-sig"))
        matches = [a for a in manifest.get("assets", []) if a.get("asset_id") == asset_id]
        if len(matches) != 1:
            raise ValueError("Refresh requires one registered model asset ID")
        record = matches[0]
        canonical_file = Path(record["file"])
        source = (root / canonical_file).resolve()
        if not source.is_relative_to(root) or source.suffix.lower() != ".3dm" or not source.is_file():
            raise ValueError("Refresh requires the registered 3DM inside its model library")
        if source.stat().st_size > MAX_MODEL_BYTES:
            raise ValueError("3DM exceeds 100 MB limit")
        source_bytes = source.read_bytes()
        if len(source_bytes) > MAX_MODEL_BYTES:
            raise ValueError("3DM exceeds 100 MB limit")
        current_hash = drafting.sha(source_bytes)
        version = uuid4().hex
        stage = Path(tempfile.mkdtemp(prefix=".refresh-", dir=root))
        final = root / "revisions" / f"{asset_id}-{version}"
        try:
            staged_source = stage / INPUT_FILENAME
            staged_source.write_bytes(source_bytes)
            snapshot = stage / "source.3dm"
            triangles, measured_hash, bounds, published_bytes = _native_triangles(
                staged_source, snapshot, stage / "triangles.json", extract)
            package = drafting.create_package(snapshot, stage / "drawing", asset_id=asset_id,
                name=record.get("product", asset_id), units="mm", up_axis="z", triangles_mm=triangles,
                plan_stem=canonical_file.stem,
                source_record={"evidence_status": "edited_linked_source", "original_path": str(source),
                               "input_sha256": current_hash, "previous_sha256": record.get("sha256"),
                               "visual_review": "not_verified_by_refresh"})
            check = drafting.audit_package(stage / "drawing", snapshot)
            if check["status"] != "success":
                raise ValueError("Refreshed drawing package did not verify")
            (stage / "triangles.json").unlink()
            prefix = final.relative_to(root).as_posix()
            dimensions_mm = package["manifest"]["source"]["dimensions_mm"]
            record.update(sha256=measured_hash, dimensions_mm=dimensions_mm, volume_m3=_volume_m3(dimensions_mm),
                          drawing_package=prefix + "/drawing", drawing_roles=["plan"],
                          revision_source=prefix + "/source.3dm", match_status="measured_geometry",
                          spatial={"bounds_source": "measured_native_mesh", "bounds_mm": bounds,
                                   "local_aabb": {"min": bounds[:3], "max": bounds[3:]},
                                   "units": "mm", "up_axis": "z", "origin": "preserved"},
                          refreshed_at=datetime.now(timezone.utc).isoformat())
            if current_hash == measured_hash:
                staged_source.unlink()
            else:
                staged_source.rename(stage / "previous-source.3dm")
                record["previous_source"] = {"file": prefix + "/previous-source.3dm", "sha256": current_hash}
            write_json(stage / PENDING_MANIFEST, manifest)
            publish_revision(stage, final, manifest_path, original, source=source,
                              input_bytes=source_bytes, published_bytes=published_bytes)
            return {"status": "executed", "model_path": str(source), "package_dir": str(final / "drawing")}
        finally:
            if stage.exists():
                shutil.rmtree(stage)
