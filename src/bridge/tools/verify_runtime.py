"""Record/verify each owner's runtime; verify shared Engine agreement at integration."""
import argparse
from functools import cache
import hashlib
import json
from pathlib import Path
from posixpath import normpath
import subprocess
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[3]
MANIFESTS = {
    "bridge": "src/bridge/RhinoBeyondBridge/runtime-manifest.json",
    "beyond": "src/bridge/RhinoBeyond/runtime-manifest.json",
}
BUNDLES = ("src/rhp/RhinoBeyondBridge/plugin-runtime", "src/rhp/RhinoBeyond/plugin-runtime")
COMPONENT_BUNDLES = dict(zip(MANIFESTS, BUNDLES))
SOURCE_ROOTS = {
    "bridge": ("src/bridge/RhinoBeyondBridge/",
               "src/bridge/Asset_Panel/", "src/runtime/RhinoTerminal/", "src/bridge/Engine/",
               "src/mcp/rhino/"),
    "beyond": ("src/bridge/RhinoBeyond/", "src/bridge/Engine/"),
}
SHARED_INPUTS = {"global.json", "src/bridge/tools/build_runtime.ps1"}
BRIDGE_INPUTS = {
    "LICENSE", "THIRD-PARTY-NOTICES.md", "pyproject.toml", "uv.lock",
    "src/bridge/build.ps1", "src/bridge/tools/build_archive_bundle.py",
    "src/mcp/__init__.py", "src/mcp/rhinobeyond.py", "src/mcp/paths.py",
    "src/mcp/drawing/PlanSection/PlanSection.py",
    "src/mcp/profiles/material/manifest.json", "asset/drawing/DrawingAssetfiles/manifest.json",
    *(f"src/mcp/asset/{name}" for name in (
        "asset_repository.py", "asset_passport.py", "legacy_format.py", "user_storage.py",
        "drafting.py", "files.py", "model_index.py", "library_index.py",
        "generation/document_generation_sources.py",
    )),
}
BRIDGE_PAYLOAD_INPUTS = (
    "asset/models/GeneratedAssetfiles/", "asset/drawing/Draftingfiles/",
    "src/bridge/Asset_Panel/web/", "src/runtime/RhinoTerminal/licenses/", "src/runtime/RhinoTerminal/src/web/",
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_digest(path):
    data = path.read_bytes()
    repository_path = "/" + path.as_posix()
    exact_bytes = (
        path.suffix.lower() in {".ico", ".glb", ".png", ".jpg", ".jpeg", ".webp", ".3dm"}
        or "/asset/drawing/Draftingfiles/pilot/" in repository_path
        or "/src/bridge/Asset_Panel/web/vendor/" in repository_path
    )
    if not exact_bytes:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


@cache
def native_source_patterns():
    # Read the compiler's item list so manifest verification follows each feature move.
    project = ROOT / "src/bridge/RhinoBeyondBridge/RhinoBeyondBridge.csproj"
    items = ElementTree.parse(project).findall(".//McpNative")
    return tuple(normpath((project.parent.relative_to(ROOT) / pattern.strip()).as_posix())
                 for item in items for pattern in item.attrib["Include"].split(";"))


def is_source(relative, component):
    path = Path(relative)
    if any(part in {"tests", "data", "bin", "obj"} or part.startswith("plugin-")
           for part in path.parts):
        return False
    if relative in SHARED_INPUTS:
        return True
    if component == "beyond" and relative == "src/bridge/RhinoBeyond/build.ps1":
        return True
    if component == "bridge":
        if relative in BRIDGE_INPUTS:
            return True
        if relative.startswith(BRIDGE_PAYLOAD_INPUTS):
            return not relative.startswith("asset/models/GeneratedAssetfiles/raw/")
        if path.parent.name == "native" and any(path.match(pattern) for pattern in native_source_patterns()):
            return True
    return relative.startswith(SOURCE_ROOTS[component]) and (
        path.suffix.lower() in {".cs", ".csproj", ".props", ".targets", ".ico", ".resx"}
        or path.name in {"NuGet.Config", "packages.lock.json"})


def source_files(root, component):
    tracked = subprocess.check_output([
        "git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"
    ]).decode().split("\0")
    return sorted({p for p in tracked if is_source(p, component) and (root / p).is_file()})


def required_outputs(component):
    """Minimum release payload, shared by recording and later verification."""
    bundle = COMPONENT_BUNDLES[component]
    entry = "RhinoBeyondBridge.rhp" if component == "bridge" else "RhinoBeyond.rhp"
    required = [f"{bundle}/{entry}", f"{bundle}/RhinoBeyond.Engine.dll"]
    if component == "bridge":
        required += [f"{bundle}/{name}" for name in (
            "LICENSE", "THIRD-PARTY-NOTICES.md", "archive/THIRD-PARTY-NOTICES.md",
            "archive/ATTRIBUTION.txt", "archive/ui/favicon.svg", "archive/ui/preferences.mjs",
            "archive/ui/vendor/LICENSE", "archive/ui/vendor/THIRD-PARTY-LICENSES.txt",
            *(f"licenses/{name}-LICENSE.txt" for name in ("Porta.Pty", "Vanara", "addon-fit", "addon-image", "xterm")),
        )]
    return required


def verify(root, manifest):
    component = manifest.get("component")
    if component not in MANIFESTS:
        return ["Unknown runtime manifest owner."]
    # A manifest cannot omit the very files that make it a runnable release.
    # Additional unrecorded files are not prohibited by this minimum contract.
    errors = [relative for relative in required_outputs(component)
              if relative not in manifest["files"]]
    for group in ("sources", "files"):
        for relative, expected in manifest[group].items():
            path = root / relative
            checksum = source_digest if group == "sources" else digest
            if not path.is_file() or checksum(path) != expected:
                errors.append(relative)
    return errors


def record(root, component):
    bundle = COMPONENT_BUNDLES[component]
    files = sorted(p.relative_to(root).as_posix() for p in (root / bundle).rglob("*") if p.is_file())
    required = required_outputs(component)
    if not all(p in files for p in required):
        raise RuntimeError("Runtime bundles are missing executables or required license notices.")
    return {"format": 1, "component": component,
            "sources": {p: source_digest(root / p) for p in source_files(root, component)},
            "files": {p: digest(root / p) for p in files}}


def verify_engine_pair(root):
    if digest(root / BUNDLES[0] / "RhinoBeyond.Engine.dll") != digest(root / BUNDLES[1] / "RhinoBeyond.Engine.dll"):
        raise RuntimeError("Bridge and RhinoBeyond must ship the same Engine binary. Build both after an Engine change.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="Record completed builds before committing.")
    parser.add_argument("--component", choices=("all", *MANIFESTS), default="all")
    args = parser.parse_args()
    selected = list(MANIFESTS) if args.component == "all" else [args.component]
    if args.component == "all":
        verify_engine_pair(ROOT)
    for component in selected:
        path = ROOT / MANIFESTS[component]
        if args.record:
            path.write_text(json.dumps(record(ROOT, component), indent=2) + "\n", encoding="utf-8")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("component") != component:
            raise SystemExit(f"Wrong runtime manifest owner: {path}")
        errors = verify(ROOT, manifest)
        if sorted(manifest["sources"]) != source_files(ROOT, component):
            errors.append("Source inventory changed; rebuild and record this component.")
        if errors:
            raise SystemExit(f"{component} runtime differs from its source/build:\n" + "\n".join(errors))
        print(f"{component}: {len(manifest['sources'])} source files, {len(manifest['files'])} runtime files verified.")


if __name__ == "__main__":
    main()
