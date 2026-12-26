"""Verify a built wheel's contents and complete offline generated asset pack."""
import argparse
import hashlib
import json
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src" / "mcp"))
from rhinobeyond.asset.asset_passport import audit_library
from rhinobeyond.asset.drafting import audit_package
from rhinobeyond.asset.asset_repository import AssetRepository
from rhinobeyond.release_validation.archive_catalogue import verify_catalogue


def verify(wheel: Path) -> dict:
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        if "rhinobeyond/__init__.py" not in names or "rhinobeyond/server.py" not in names:
            raise ValueError("The public rhinobeyond package is missing")
        development = [name for name in names if name.startswith((
            "rhinobeyond/runtime/", "rhinobeyond/tests/", "rhinobeyond/guide_build/",
            "rhinobeyond/release_validation/")) or name in {
                "rhinobeyond/rhinobeyond.py", "rhinobeyond/고칠거.md", "rhinobeyond/rhino_bridge.py"}]
        if development:
            raise ValueError(f"Development-only files in wheel: {development}")
        for filename in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
            if not any(name.endswith(".dist-info/licenses/" + filename) for name in names):
                raise ValueError(f"Distribution license missing: {filename}")
        forbidden = []
        for name in names:
            path = Path(name)
            if (path.is_absolute() or ".." in path.parts
                    or path.suffix.lower() in {".skp", ".3dm", ".gh", ".ghx", ".gha", ".dll", ".pdb", ".sqlite3"}
                    or "/IkeaFurniturefiles/" in name
                    or "/raw/" in name or "/examples/" in name
                    or any(f"/{lib}/models/" in name for lib in ("IkeaFurniturefiles", "DrawingAssetfiles", "DiagramAssetfiles"))):
                forbidden.append(name)
        if forbidden:
            raise ValueError(f"Forbidden archive members: {forbidden}")
        prefix = "rhinobeyond/data/GeneratedAssetfiles/"
        if prefix + "previews/render-record.json" not in names:
            raise ValueError("Preview derivation record missing")
        glbs = [n for n in names if n.endswith(".glb")]
        if len(glbs) != 50 or any(not n.startswith(prefix + "models/") for n in glbs):
            raise ValueError("Wheel must contain exactly the 50 generated GLBs")
        with tempfile.TemporaryDirectory(prefix="rhinobeyond-release-audit-") as tmp:
            archive.extractall(tmp)
            result = audit_library(Path(tmp) / prefix)
            generated = Path(tmp) / prefix
            sources = json.loads((generated / "source-register.json").read_text())
            assets = {a["asset_id"]: a for a in json.loads((generated / "manifest.json").read_text())["assets"]}
            if sources["errors"] or len(sources["assets"]) != len(assets):
                raise ValueError("Source register has errors or incomplete coverage")
            for record in sources["assets"]:
                if record["model_sha256"] != assets[record["asset_id"]]["sha256"]:
                    raise ValueError("Source register does not match packaged models")
                captured = record["recorded_generation"].get("captured_generation")
                if captured:
                    source_image = (generated / captured["input_image_file"]).resolve()
                    if not source_image.is_relative_to(generated.resolve()) or hashlib.sha256(source_image.read_bytes()).hexdigest() != captured["image"]["output_sha256"]:
                        raise ValueError("Captured generation image is missing or changed")
            drafts = Path(tmp) / "rhinobeyond/data/Draftingfiles"
            pilot = json.loads((drafts / "manifest.json").read_text())
            drawing_audits = []
            for record in pilot["assets"]:
                package = (drafts / record["package"]).resolve()
                package.relative_to(drafts.resolve())
                audit = audit_package(package, generated / assets[record["asset_id"]]["file"])
                if audit["status"] != "success":
                    raise ValueError(f"Drawing audit failed: {audit}")
                drawing_audits.append(audit)
            result["drawing_packages_checked"] = len(drawing_audits)
            result["drawing_files_checked"] = sum(a["checked_files"] for a in drawing_audits)
            result["source_records_checked"] = len(sources["assets"])
            archive_catalogue = AssetRepository({"generated": generated, "drafting": drafts,
                                                "drawing": Path(tmp) / "rhinobeyond/data/DrawingAssetfiles"})
            catalogue = archive_catalogue.catalogue()
            verify_catalogue(catalogue)
            for filename in ("index.html", "style.css", "app.js", "karamba.js", "karamba-help.js", "panel-theme.js", "panel.css", "analysis-view.mjs", "favicon.svg", "vendor/model-viewer.min.js", "vendor/LICENSE", "vendor/THIRD-PARTY-LICENSES.txt", "vendor/version.json"):
                if "rhinobeyond/library_ui/" + filename not in names:
                    raise ValueError(f"Archive UI file missing: {filename}")
            result["object_archive"] = catalogue["counts"]
            result["object_archive_ui"] = "packaged, including offline viewer"
    result.update(wheel=wheel.name, wheel_size_mb=round(wheel.stat().st_size / 1_000_000, 2),
                  distribution_check="no third-party model binaries, raw downloads or example projects")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    args = parser.parse_args()
    result = verify(args.wheel)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "success" else 1)
