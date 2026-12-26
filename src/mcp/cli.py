"""rhinobeyond command line.

Subcommands:
  serve         start the MCP server (default when no subcommand is given)
  fetch-assets  restore bundled generated assets and report missing community models
  doctor        check directories, manifests, and the state DB location
  paths         print every resolved directory and the state DB location
  design-codes  list the design code profiles and any profile files that fail validation
  solve         one native structural study: JSON request on stdin, JSON reply
                on stdout (the Rhino panel's solver)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser
from pathlib import Path
from tempfile import TemporaryFile

from rhinobeyond import __version__, paths
from rhinobeyond.asset.files import file_sha256

_GENERATED_LIBRARY = "RHINO_MCP_GENERATED_ASSET_DIR"

# Canonical manifest IDs supply the human-readable CLI labels.
_MODEL_LIBRARY_IDS = {
    "RHINO_MCP_DRAWING_ASSET_DIR": "drawing_assets",
    "RHINO_MCP_DIAGRAM_ASSET_DIR": "diagram_assets",
    _GENERATED_LIBRARY: "generated_assets",
}
_MODEL_LIBRARIES = tuple((variable, library_id.replace("_", " "))
                         for variable, library_id in _MODEL_LIBRARY_IDS.items())


def cmd_audit_assets(args: argparse.Namespace) -> int:
    """Verify the bundled generated pack, including embedded/sidecar agreement."""
    from rhinobeyond.asset.asset_passport import audit_library
    try:
        result = audit_library(Path(paths.resolve_dir("RHINO_MCP_GENERATED_ASSET_DIR")))
    except (OSError, ValueError, KeyError) as exc:
        result = {"status": "error", "message": str(exc)}
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "success" else 1


def _load_manifest(library_dir: Path) -> dict | None:
    manifest_path = library_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def _asset_status(library_dir: Path, asset: dict) -> tuple[str, str]:
    """Return (status, detail) for one manifest asset."""
    rel = asset.get("file")
    if not rel:
        return "no-file", "manifest entry has no file field"
    target = library_dir / rel
    if not target.is_file():
        return "missing", str(target)
    expected = (asset.get("sha256") or "").upper()
    # Some entries carry non-hash markers like "placeholder"; only a real
    # 64-hex digest is verifiable.
    if len(expected) == 64 and file_sha256(target) != expected:
        return "hash-mismatch", str(target)
    return "ok", str(target)


def _inspect_generated(library_dir, manifest, bundle, access, verbose):
    from rhinobeyond.asset.bundled_recovery import asset_files, restore_asset

    source_assets = None
    problems = 0
    for asset in manifest.get("assets", []):
        asset_id = asset["asset_id"]
        try:
            files = asset_files(library_dir, asset)
            issues = [(file, status) for file in files if (status := file.status()) != "ok"]
        except (KeyError, ValueError, OSError) as exc:
            print(f"  invalid        {asset_id}: {exc}")
            problems += 1
            continue
        if not issues:
            if verbose:
                print(f"  ok            {asset_id}")
            continue

        if access is paths.LibraryAccess.RECOVERY:
            try:
                if bundle is None:
                    raise FileNotFoundError("generated asset bundle missing")
                if source_assets is None:
                    source_manifest = json.loads(bundle.joinpath("manifest.json").read_text(encoding="utf8"))
                    source_assets = {entry["asset_id"]: entry for entry in source_manifest["assets"]}
                if asset_id not in source_assets:
                    raise ValueError("asset is absent from the generated bundle")
                changed = restore_asset(library_dir, files, bundle, source_assets[asset_id])
                if changed or verbose:
                    print(f"  {'restored' if changed else 'ok':13} {asset_id}")
                continue
            except (KeyError, ValueError, OSError) as exc:
                print(f"  repair failed {asset_id}: {exc}")

        problems += 1
        for file, status in issues:
            print(f"  {status:13} {asset_id}")
            print(f"                expected file: {file.path}")
            print(f"                expected sha256: {file.sha256}")
            if file.source_url:
                print(f"                recorded source: {file.source_url}")
    return problems


def cmd_fetch_assets(args: argparse.Namespace) -> int:
    """Restore generated assets locally and report manual community downloads."""
    access = paths.LibraryAccess.READ_ONLY if args.no_download else paths.LibraryAccess.RECOVERY
    missing_urls: list[str] = []
    problems = 0
    for env_var, label in _MODEL_LIBRARIES:
        try:
            library_dir = Path(paths.resolve_dir(env_var, access=access))
        except OSError as exc:
            print(f"[{label}] cannot prepare library: {exc}")
            problems += 1
            continue
        try:
            manifest = _load_manifest(library_dir)
            bundle = paths.bundled_library(env_var) if env_var == _GENERATED_LIBRARY else None
            if manifest is None and access is paths.LibraryAccess.READ_ONLY and not os.environ.get(env_var):
                scaffold = bundle if env_var == _GENERATED_LIBRARY else paths.bundled_library(env_var)
                if scaffold is not None:
                    manifest = json.loads(scaffold.joinpath("manifest.json").read_text(encoding="utf8"))
        except (OSError, ValueError) as exc:
            print(f"[{label}] cannot read manifest at {library_dir}: {exc}")
            problems += 1
            continue
        if manifest is None:
            print(f"[{label}] no manifest at {library_dir}")
            problems += 1
            continue
        print(f"\n[{label}] {library_dir}")
        if env_var == _GENERATED_LIBRARY:
            problems += _inspect_generated(library_dir, manifest, bundle, access, args.verbose)
            continue

        for asset in manifest.get("assets", []):
            status, _ = _asset_status(library_dir, asset)
            if status == "ok":
                if args.verbose:
                    print(f"  ok            {asset['asset_id']}")
                continue
            problems += 1
            url = asset.get("warehouse_url") or ""
            print(f"  {status:13} {asset['asset_id']}")
            print(f"                expected file: {asset.get('file')}")
            if asset.get("sha256"):
                print(f"                expected sha256: {asset['sha256']}")
            if url:
                print(f"                download from: {url}")
                if status == "missing":
                    missing_urls.append(url)
            else:
                print("                no recorded source URL - supply your own file")
    if problems == 0:
        print("\nAll manifest assets are present with matching hashes.")
        return 0
    print(f"\n{problems} asset(s) need attention.")
    if missing_urls:
        print("Save each community download at its expected path, then re-run `rhinobeyond fetch-assets`.")
    if access is paths.LibraryAccess.READ_ONLY:
        print("Re-run without --report-only to restore generated files from the bundle.")
    if args.open and missing_urls:
        for url in missing_urls:
            webbrowser.open(url)
        print(f"Opened {len(missing_urls)} source page(s) in your browser.")
    return 1


def cmd_doctor(args: argparse.Namespace) -> int:
    from rhinobeyond.asset.library_index import AssetLibraryIndexer

    ok = True

    def check(label: str, passed: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and passed
        mark = "ok  " if passed else "FAIL"
        print(f"  {mark}  {label}" + (f" - {detail}" if detail else ""))

    print(f"rhinobeyond {__version__} doctor\n")
    print("Directories:")
    for env_var in paths.LIBRARY_DIRS:
        try:
            resolved = Path(paths.resolve_dir(env_var))
        except OSError as exc:
            check(paths.LIBRARY_DIRS[env_var], False, str(exc))
            continue
        check(f"{paths.LIBRARY_DIRS[env_var]}", resolved.is_dir(), str(resolved))

    print("Manifests:")
    for env_var, label in _MODEL_LIBRARIES:
        try:
            library_dir = Path(paths.resolve_dir(env_var))
            if not (library_dir / "manifest.json").is_file():
                check(label, False, "manifest.json missing")
                continue
            index = AssetLibraryIndexer(library_dir, _MODEL_LIBRARY_IDS[env_var], label)
            if not index.manifest_loaded:
                raise ValueError("library_id does not match this directory")
            assets = index.assets.values()
            present = sum(_asset_status(library_dir, asset)[0] == "ok" for asset in assets)
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
            check(label, False, f"manifest.json invalid: {exc}")
            continue
        check(label, True, f"{present}/{len(assets)} model files present")

    print("State database:")
    try:
        db_path = Path(paths.resolve_state_db())
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            with db_path.open("r+b"):
                pass
        with TemporaryFile(dir=db_path.parent) as probe:
            probe.write(b"ok")
        check("state DB location writable", True, str(db_path))
    except OSError as exc:
        check("state DB location writable", False, str(exc))

    print("\nAll checks passed." if ok else "\nSome checks failed (see above).")
    return 0 if ok else 1


def cmd_paths(args: argparse.Namespace) -> int:
    for env_var, name in paths.LIBRARY_DIRS.items():
        print(f"{name:20} {paths.resolve_dir(env_var)}   ({env_var})")
    print(f"{'state DB':20} {paths.resolve_state_db()}   ({paths.STATE_DB_ENV})")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from rhinobeyond.server import serve_standalone

    return serve_standalone()


def cmd_design_codes(args: argparse.Namespace) -> int:
    from rhinobeyond.analysis.design_codes import listing
    data = listing()
    if args.json:
        print(json.dumps(data, indent=2))
        return 1 if data["problems"] else 0
    print(f"Design code profiles (default: {data['default']}; user folder: {data['user_dir']})\n")
    for p in data["profiles"]:
        state = "verified" if p["verified"] else "UNVERIFIED: " + ", ".join(p["unverified"])
        print(f"  {p['id']:<16} {p['name']}  [{p['origin']}; {state}]")
    for problem in data["problems"]:
        print(f"  ! {problem}")
    return 1 if data["problems"] else 0


def cmd_solve(args: argparse.Namespace) -> int:
    import io
    from rhinobeyond.analysis.structure_study import main as solve
    # utf-8-sig: .NET writes a byte-order mark to a child's stdin when the console encoding is UTF-8
    return solve(io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8-sig"),
                 io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8"))


def cmd_library(args: argparse.Namespace) -> int:
    from rhinobeyond.asset.asset_repository import serve_library
    return serve_library(args.port, args.open)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rhinobeyond",
        description="RhinoBeyond MCP server for Rhino 8 (semantic scene layer, "
        "curated asset libraries, Karamba capsules).",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="start the MCP server (default)")
    fetch = sub.add_parser(
        "fetch-assets", help="restore generated files from the bundle and report missing community files"
    )
    fetch.add_argument("--no-download", "--report-only", action="store_true",
                       help="only report missing or invalid files without restoring them")
    fetch.add_argument(
        "--open", action="store_true", help="open missing assets' source pages"
    )
    fetch.add_argument(
        "--verbose", action="store_true", help="also list assets that are ok"
    )
    sub.add_parser("doctor", help="check directories, manifests, and the state DB location")
    sub.add_parser("paths", help="print resolved directories")
    sub.add_parser("audit-assets", help="verify generated GLBs, embedded passports, contracts and previews offline")

    sub.add_parser("solve", help="native structural study: JSON on stdin, JSON on stdout")
    codes = sub.add_parser("design-codes", help="list and validate design code profiles")
    codes.add_argument("--json", action="store_true", help="machine-readable listing")

    library = sub.add_parser("library", help="open the unified model and drawing archive")
    library.add_argument("--port", type=int, default=8767, help="loopback HTTP port (default: 8767)")
    library.add_argument("--open", action="store_true", help="open the archive in your browser")

    args = parser.parse_args(argv)
    # The desktop runtime belongs to the checkout, not the portable wheel.
    if argv is None and args.command != "solve" and Path(__file__).with_name("rhinobeyond.py").is_file():
        from rhinobeyond.runtime.desktop_runtime import ensure_desktop_runtime
        ensure_desktop_runtime(["-m", "rhinobeyond", *sys.argv[1:]])
    handlers = {
        None: cmd_serve,
        "serve": cmd_serve,
        "fetch-assets": cmd_fetch_assets,
        "doctor": cmd_doctor,
        "paths": cmd_paths,
        "library": cmd_library,
        "audit-assets": cmd_audit_assets,
        "solve": cmd_solve,
        "design-codes": cmd_design_codes,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
