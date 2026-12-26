import asyncio
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from xml.etree import ElementTree

import ezdxf
import pytest
from fastmcp import Client, FastMCP
from mcp.shared.exceptions import MCPError

from rhinobeyond import paths
from rhinobeyond.asset import drawing_assets
from rhinobeyond.asset.asset_repository import AssetRepository
from rhinobeyond.asset.drafting import audit_package
from rhinobeyond.asset.preparation import SCHEMA, prepare, sha
from rhinobeyond.asset.library_index import AssetLibraryIndexer
from rhinobeyond.asset.tools import register
from rhinobeyond.retrieval_store import RhinoBeyondStore
from rhinobeyond.startup import create_server


def manifest(root, library, *assets):
    root.mkdir(exist_ok=True)
    (root / "manifest.json").write_text(json.dumps({"library_id": library, "assets": assets}), encoding="utf-8")


def extract_fixture(request):
    input_bytes = Path(request["source_path"]).read_bytes()
    normalized_bytes = b"ASSETS::3D " + input_bytes.removeprefix(b"ASSETS::3D ")
    Path(request["normalized_path"]).write_bytes(normalized_bytes)
    width = int(normalized_bytes.split()[-1])
    triangles = [[[0, 0, 0], [width, 0, 0], [width, 300, 450]],
                 [[0, 0, 0], [width, 300, 450], [0, 300, 0]]]
    artifact = {"schema": "rhinobeyond-triangles/v1", "units": "mm", "up_axis": "z", "origin": "preserved",
                "input_sha256": hashlib.sha256(input_bytes).hexdigest(),
                "source_sha256": hashlib.sha256(normalized_bytes).hexdigest(), "triangle_count": 2,
                "bounds_mm": [0, 0, 0, width, 300, 450]}
    contents = json.dumps({**artifact, "triangles_mm": triangles}).encode()
    Path(request["output_path"]).write_bytes(contents)
    return {**request, **artifact, "status": "success", "complete": True,
            "triangles_sha256": hashlib.sha256(contents).hexdigest()}


def test_register_and_refresh_plan(tmp_path, call_tool):
    roots = {key: tmp_path / key for key in ("generated", "drawing", "drafting")}
    manifest(roots["drawing"], "drawing_assets")
    manifest(roots["generated"], "generated_assets", {"asset_id": "chair", "file": "chair.glb", "license": "CC-BY-4.0"})
    (roots["generated"] / "chair.glb").write_bytes(b"legacy source fixture")
    source = tmp_path / "Reviewed Input.3DM"
    source.write_bytes(b"mock 3DM, width 600")
    fail_extract = False
    extract_version = 4
    requests = []

    def bridge(payload, **_):
        request = json.loads(payload)
        requests.append(request["type"])
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"drawing_asset_extract": extract_version}})
        assert request["type"] == "drawing_asset_extract"
        staged_source = Path(request["source_path"])
        assert staged_source.parent.parent == roots["drawing"]
        if fail_extract:
            return json.dumps({"status": "error", "message": "Fixture extraction failure"})
        return json.dumps(extract_fixture(request))

    server = FastMCP("Asset tests")
    register(server, SimpleNamespace(
        DRAWING_LIBRARY_DIR=roots["drawing"], DRAFTING_LIBRARY_DIR=roots["drafting"],
        GENERATED_LIBRARY_DIR=roots["generated"], _send_and_receive=bridge,
        drawing_asset_indexer=AssetLibraryIndexer(roots["drawing"], "drawing_assets", "drawing"),
        generated_asset_indexer=AssetLibraryIndexer(roots["generated"], "generated_assets", "generated"),
        diagram_asset_indexer=SimpleNamespace(assets={}),
    ))

    def check_package(result, width, stem):
        assert result["status"] == "executed", result
        assert set(result) == {"status", "model_path", "package_dir"}
        asset, = json.loads((roots["drawing"] / "manifest.json").read_text())["assets"]
        assert asset["drawing_roles"] == ["plan"]
        assert asset["category"] == "Office Chairs"
        assert asset["volume_m3"] == {600: 0.081, 900: 0.1215}[width]
        assert asset["license"] == asset["legacy_source"]["license"] == "CC-BY-4.0"
        model_file = Path(result["model_path"])
        assert model_file.read_bytes() == f"ASSETS::3D mock 3DM, width {width}".encode()
        assert asset["sha256"] == sha(model_file)
        assert (roots["drawing"] / asset.get("revision_source", asset["published_source"])).read_bytes() == model_file.read_bytes()
        package = Path(result["package_dir"])
        assert {p.name for p in package.iterdir()} == {f"{stem}.svg", f"{stem}.dxf", "drawing.json",
                                                     "views.json", "dimensions.json"}
        dxf = ezdxf.readfile(package / f"{stem}.dxf")
        assert dxf.units == ezdxf.units.MM
        polyline, = dxf.modelspace().query("LWPOLYLINE")
        assert max(x for x, _ in polyline.get_points("xy")) == width
        svg_root = ElementTree.parse(package / f"{stem}.svg").getroot()
        assert svg_root.attrib["width"] == f"{width / 50 + 10:.5f}mm"
        _, drawings = call_tool(server, "asset_00-search_list", asset_id="chair")
        assert drawings["manifest"]["scales"] == [50]
        representation, = drawings["manifest"]["representations"]
        assert (representation["view"], representation["scale"]) == ("plan", 50)
        assert audit_package(package, Path(result["model_path"]))["status"] == "success"

        async def resources():
            async with Client(server) as client:
                svg, = await client.read_resource(drawings["plan_svg_uri"])
                assert svg.text.encode() == (package / f"{stem}.svg").read_bytes()
                with pytest.raises(MCPError, match="No declared drawing representation"):
                    await client.read_resource("rhinobeyond://drawing/chair/drawing/front/50")

        asyncio.run(resources())
        archive = AssetRepository(roots)
        drawing = archive.records["chair"]["drawing"]
        assert drawing["sheets"] == []
        view, = drawing["views"]
        for fmt in ("svg", "dxf"):
            assert archive.read_file(view[fmt]) == (package / f"{stem}.{fmt}").read_bytes()
        return package

    options = {"asset_id": "chair", "name": "Chair", "source_3dm": str(source),
               "description": "Reading chair", "tags": ["seating"]}
    manifest_path = roots["drawing"] / "manifest.json"
    empty_manifest = manifest_path.read_bytes()
    for category_args in ({}, {"category": " \t "}):
        _, refused = call_tool(server, "asset_04-register", **options, **category_args)
        assert refused["error_code"] == "invalid_arguments"
        assert requests == []
        assert manifest_path.read_bytes() == empty_manifest
    options["category"] = "Office Chairs"
    _, registered = call_tool(server, "asset_04-register", **options)
    original = check_package(registered, 600, "model")
    unchanged_manifest = manifest_path.read_bytes()
    requests.clear()
    _, duplicate = call_tool(server, "asset_04-register", **options)
    assert duplicate["error_code"] == "asset_id_already_exists"
    assert duplicate["message"]
    assert requests == []
    assert manifest_path.read_bytes() == unchanged_manifest
    _, listed = call_tool(server, "asset_00-search_list", category="OFFICE CHAIRS")
    assert listed["assets"] == [{"name": "Chair", "category": "Office Chairs", "volume_m3": 0.081}]
    _, details = call_tool(server, "asset_01-get", name="Chair")
    details = details["asset"]
    assert details["asset_id"] == "chair" and details["asset_dimension"] == "3d"
    assert details["description"] == "Reading chair" and details["tag"] == ["seating"]
    assert details["dimensions_mm"] == {"width": 600, "depth": 300, "height": 450}
    assert details["volume_m3"] == 0.081 and details["drawing_roles"] == ["plan"]
    assert details["2d_ready"] and details["3d_ready"]
    assert Path(registered["model_path"]).name == "model.3dm"
    assert source.read_bytes() == b"mock 3DM, width 600"
    registered_asset, = json.loads((roots["drawing"] / "manifest.json").read_text())["assets"]
    assert registered_asset["source"] | {"registered_at": None} == {
        "path": str(source), "sha256": sha(source), "registered_at": None,
        "visual_review": "not_verified_by_registration",
    }
    original_files = {path.name: path.read_bytes() for path in original.iterdir()}

    # An earlier registered 3DM can have a different stem and extension case.
    renamed = Path(registered["model_path"]).with_name("Chair.v2.3DM")
    Path(registered["model_path"]).rename(renamed)
    recorded = json.loads(manifest_path.read_text())
    recorded["assets"][0]["file"] = renamed.relative_to(roots["drawing"]).as_posix()
    recorded["assets"][0]["name"] = "Legacy Chair"
    manifest_path.write_text(json.dumps(recorded), encoding="utf-8")

    # A running older Bridge must leave the existing asset and its manifest intact.
    extract_version = 3
    previous_manifest = manifest_path.read_bytes()
    previous_model = renamed.read_bytes()
    for tool, args in (("asset_04-register", {**options, "replace_existing": True}),
                       ("asset_03-refresh", {"asset_id": "chair"})):
        requests.clear()
        _, refused = call_tool(server, tool, **args)
        assert refused["registration_applied"] is False
        assert "drawing_asset_extract" in refused["message"]
        assert requests == ["get_rhino_context"]
        assert renamed.read_bytes() == previous_model
        assert manifest_path.read_bytes() == previous_manifest

    extract_version = 4
    renamed.write_bytes(b"mock 3DM, width 900")
    fail_extract = True
    _, failed = call_tool(server, "asset_03-refresh", asset_id="chair")
    assert failed["registration_applied"] is False
    assert renamed.read_bytes() == b"mock 3DM, width 900"
    assert json.loads(manifest_path.read_text()) == recorded

    fail_extract = False
    _, refreshed = call_tool(server, "asset_03-refresh", asset_id="chair")
    assert Path(refreshed["model_path"]) == renamed
    check_package(refreshed, 900, "Chair.v2")
    _, latest = call_tool(server, "asset_01-get", asset_id="chair")
    assert latest["asset"]["volume_m3"] == 0.1215

    _, replaced = call_tool(server, "asset_04-register",
                           **{**options, "category": " office chairs ", "name": "Reading Chair"},
                           replace_existing=True)
    assert Path(replaced["model_path"]) == renamed
    check_package(replaced, 600, "Chair.v2")
    _, updated = call_tool(server, "asset_01-get", name="Reading Chair")
    assert updated["asset"]["asset_id"] == "chair"
    _, listed = call_tool(server, "asset_00-search_list", category="Office Chairs")
    assert [asset["name"] for asset in listed["assets"]] == ["Reading Chair"]
    assert json.loads(manifest_path.read_text())["assets"][0]["file"] == recorded["assets"][0]["file"]
    assert {path.name: path.read_bytes() for path in original.iterdir()} == original_files
    backups = roots["drawing"] / "manifest-backups"
    assert not backups.exists()

    # A registered 3DM may predate drawing publication. Refresh creates its first package.
    existing = json.loads(manifest_path.read_text())
    existing["assets"][0].pop("drawing_package")
    manifest_path.write_text(json.dumps(existing), encoding="utf-8")
    assert AssetRepository(roots).records["chair"]["drawing"] is None
    backups.mkdir()
    archived = backups / "previous.json"
    archived.write_bytes(manifest_path.read_bytes())

    _, generated = call_tool(server, "asset_03-refresh", asset_id="chair")
    assert Path(generated["model_path"]) == renamed
    check_package(generated, 600, "Chair.v2")
    assert list(backups.iterdir()) == [archived]
    assert json.loads(archived.read_bytes()) == existing


@pytest.fixture
def linked_asset(tmp_path):
    source = tmp_path / "linked.3dm"
    source.write_bytes(b"fixture width 800")
    manifest(tmp_path, "drawing_assets", {"asset_id": "chair", "file": source.name, "sha256": sha(source)})
    reviewed = tmp_path / "reviewed.3dm"
    reviewed.write_bytes(b"fixture width 1000")

    def extract(source_path, normalized_path, output_path):
        return extract_fixture(dict(source_path=source_path, normalized_path=normalized_path,
                                    output_path=output_path))

    def publish(operation, native_extract=extract):
        if operation == "refresh":
            return drawing_assets.refresh_registered_asset(tmp_path, "chair", extract=native_extract)
        return drawing_assets.register_prepared_3dm(tmp_path, source_3dm=str(reviewed), asset_id="chair",
            name="Chair", category="chairs", tags=[], description="", source_url="",
            replace_existing=True, extract=native_extract)

    return source, tmp_path / "manifest.json", publish


@pytest.mark.parametrize(("first", "second"), [("register", "refresh"), ("refresh", "register")])
def test_publications_share_lock(linked_asset, first, second):
    source, manifest_path, publish = linked_asset
    reviewed = source.with_name("reviewed.3dm")
    previous = (source.read_bytes(), manifest_path.read_bytes(), reviewed.read_bytes())
    overlaps = []

    def overlap(source_path, normalized_path, output_path):
        # The first native measurement is outstanding while a second request tries to publish.
        with pytest.raises(OSError):
            publish(second)
        assert (source.read_bytes(), manifest_path.read_bytes(), reviewed.read_bytes()) == previous
        overlaps.append(source_path)
        return extract_fixture(dict(source_path=source_path, normalized_path=normalized_path,
                                    output_path=output_path))

    assert publish(first, overlap)["status"] == "executed"
    assert len(overlaps) == 1
    assert publish(second)["status"] == "executed"
    asset, = json.loads(manifest_path.read_bytes())["assets"]
    assert asset["sha256"] == sha(source)
    assert reviewed.read_bytes() == previous[2]


@pytest.mark.parametrize("tool", ["asset_03-refresh", "asset_04-register"])
@pytest.mark.parametrize("fault", ["unconfirmed", "index"])
def test_publication_recovery(linked_asset, monkeypatch, call_tool, tool, fault):
    source, manifest_path, _ = linked_asset
    root = manifest_path.parent
    previous_manifest = manifest_path.read_bytes()
    previous_model = source.read_bytes()
    index = AssetLibraryIndexer(root, "drawing_assets", "drawing")
    draws = []

    def bridge(payload, **_):
        request = json.loads(payload)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"drawing_asset_extract": 4}})
        draws.append(request["type"])
        return json.dumps(extract_fixture(request))

    def fail_publication(*_args, **_kwargs):
        raise drawing_assets.PublicationUnconfirmed(f"Reconcile held-source.3dm with {source}")

    def fail_index():
        raise OSError("Index is temporarily unavailable")

    server = FastMCP("Asset recovery tests")
    register(server, SimpleNamespace(
        DRAWING_LIBRARY_DIR=root, DRAFTING_LIBRARY_DIR=root,
        GENERATED_LIBRARY_DIR=root, _send_and_receive=bridge,
        drawing_asset_indexer=index,
        generated_asset_indexer=SimpleNamespace(assets={}, get=lambda _asset_id: None),
        diagram_asset_indexer=SimpleNamespace(assets={}),
    ))
    args = {"asset_id": "chair"}
    if tool == "asset_04-register":
        args.update(source_3dm=str(root / "reviewed.3dm"), name="Chair", category="Chairs", replace_existing=True)
    if fault == "unconfirmed":
        monkeypatch.setattr(drawing_assets, "publish_revision", fail_publication)
    else:
        monkeypatch.setattr(index, "_load", fail_index)

    raw, response = call_tool(server, tool, **args)
    assert raw.structured_content == response
    assert draws == ["drawing_asset_extract"]
    assert response["status"] == "error"
    assert response["message"] and response["next_step_guide"]
    if fault == "unconfirmed":
        assert response["error_code"] == "asset_publication_unconfirmed"
        assert response["registration_applied"] is None and response["requires_reconciliation"] is True
        assert "held-source.3dm" in response["message"] and str(source) in response["message"]
        assert manifest_path.read_bytes() == previous_manifest
        assert source.read_bytes() == previous_model
    else:
        assert response["error_code"] == "asset_index_refresh_failed"
        assert response["registration_applied"] is True and response["live_index_refreshed"] is False
        assert "Reconnect" in response["next_step_guide"]
        assert manifest_path.read_bytes() != previous_manifest
        published = AssetLibraryIndexer(root, "drawing_assets", "drawing").get("chair")
        assert audit_package(root / published["drawing_package"], source)["status"] == "success"


def editor_save(source, contents):
    staged = source.with_suffix(".editor-tmp")
    staged.write_bytes(contents)
    subprocess.run([sys.executable, "-c", "import os, sys; os.replace(*sys.argv[1:])", staged, source],
                   check=True, capture_output=True)


@pytest.mark.parametrize("operation", ["register", "refresh"])
@pytest.mark.parametrize("when", ["publication", "rollback"])
def test_external_save_survives(linked_asset, monkeypatch, operation, when):
    source, manifest_path, publish = linked_asset
    original_manifest = manifest_path.read_bytes()
    editor_bytes = b"external edit width 1200"
    phase = "publication"

    # Schedule a separate editor's atomic save just before the publisher's file operation.
    def interleave(move):
        def run(old, new):
            nonlocal phase
            if Path(new) == manifest_path and when == "rollback":
                phase = "rollback"
                raise OSError("fixture manifest failure")
            if phase == when and source in (Path(old), Path(new)):
                editor_save(source, editor_bytes)
                phase = "saved"
            return move(old, new)
        return run

    for name in ("replace", "rename", "link"):
        monkeypatch.setattr(os, name, interleave(getattr(os, name)))

    error = drawing_assets.PublicationUnconfirmed if when == "rollback" else ValueError
    with pytest.raises(error):
        publish(operation)
    assert phase == "saved"
    assert source.read_bytes() == editor_bytes
    assert manifest_path.read_bytes() == original_manifest


def test_second_save_retains_both(linked_asset, monkeypatch):
    source, manifest_path, publish = linked_asset
    original_manifest = manifest_path.read_bytes()
    first, second = b"first edit width 1000", b"second edit width 1200"

    def interleave(move):
        def run(old, new):
            if Path(old) == source:
                editor_save(source, first)
            elif Path(new) == source:
                editor_save(source, second)
            return move(old, new)
        return run

    for name in ("rename", "link"):
        monkeypatch.setattr(os, name, interleave(getattr(os, name)))

    with pytest.raises(drawing_assets.PublicationUnconfirmed) as error:
        publish("refresh")
    held, = (source.parent / "revisions").glob("*/held-source.3dm")
    assert held.read_bytes() == first
    assert str(held) in str(error.value)
    assert source.read_bytes() == second
    assert manifest_path.read_bytes() == original_manifest


def test_interrupted_claim_retained(linked_asset, monkeypatch):
    source, manifest_path, publish = linked_asset
    original, original_manifest = source.read_bytes(), manifest_path.read_bytes()
    rename = os.rename

    def interrupt(old, new):
        rename(old, new)
        if Path(old) == source:
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "rename", interrupt)
    with pytest.raises(KeyboardInterrupt):
        publish("refresh")
    held, = (source.parent / "revisions").glob("*/held-source.3dm")
    assert held.read_bytes() == original
    assert not source.exists()
    assert manifest_path.read_bytes() == original_manifest


def open_editor_handle(source):
    if os.name != "nt":
        return source.open("r+b")

    # Match editors that allow rename while keeping the original file open for writing.
    import _winapi
    import msvcrt
    share_read_write_delete = 0x1 | 0x2 | 0x4
    handle = _winapi.CreateFile(str(source), _winapi.GENERIC_WRITE, share_read_write_delete, 0,
                                _winapi.OPEN_EXISTING, 0, 0)
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY), "wb")


@pytest.fixture
def fail_manifest(linked_asset):
    _, manifest_path, _ = linked_asset
    replace = os.replace

    def fail(old, new):
        if Path(new) == manifest_path:
            raise OSError("fixture manifest failure")
        return replace(old, new)

    return fail


@pytest.mark.parametrize("phase", ["publication", "rollback"])
def test_late_editor_write_retained(linked_asset, monkeypatch, fail_manifest, phase):
    source, _, publish = linked_asset
    original = source.read_bytes()
    rename = os.rename
    with ExitStack() as handles:
        def open_before_rollback(old, new):
            nonlocal editor
            if Path(new).name == "held-rollback.3dm":
                editor = handles.enter_context(open_editor_handle(source))
            return rename(old, new)

        if phase == "publication":
            editor = handles.enter_context(open_editor_handle(source))
            result = publish("refresh")
            revision = Path(result["package_dir"]).parent
            retained = revision / "held-source.3dm"
            assert source.read_bytes() == b"ASSETS::3D " + original
        else:
            monkeypatch.setattr(os, "replace", fail_manifest)
            monkeypatch.setattr(os, "rename", open_before_rollback)
            with pytest.raises(OSError, match="fixture manifest failure") as error:
                publish("refresh")
            revision, = (source.parent / "revisions").iterdir()
            retained = revision / "held-rollback.3dm"
            assert str(retained) in str(error.value)
            assert source.read_bytes() == original

        editor.seek(0)
        editor.write(b"late write")
        editor.truncate()
    assert retained.read_bytes() == b"late write"
    assert (revision / "previous-source.3dm").read_bytes() == original


@pytest.mark.parametrize("normalized", [False, True])
def test_manifest_source_write_guard(linked_asset, monkeypatch, normalized):
    source, manifest_path, publish = linked_asset
    if normalized:
        source.write_bytes(b"ASSETS::3D fixture width 800")
    replace = os.replace
    writer_status = None

    def write_during_commit(old, new):
        nonlocal writer_status
        if Path(new) == manifest_path:
            try:
                with source.open("r+b") as editor:
                    editor.write(b"external")
                    editor.truncate()
            except PermissionError:
                writer_status = "blocked"
            else:
                writer_status = "saved"
        return replace(old, new)

    monkeypatch.setattr(os, "replace", write_during_commit)
    if os.name == "nt":
        publish("refresh")
        assert writer_status == "blocked"
        published, = json.loads(manifest_path.read_bytes())["assets"]
        assert published["sha256"] == sha(source)
        with source.open("r+b") as editor:
            editor.write(b"after commit")
    else:
        with pytest.raises(drawing_assets.PublicationUnconfirmed):
            publish("refresh")
        assert writer_status == "saved"
        assert source.read_bytes() == b"external"


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing modes")
def test_active_writer_keeps_source(linked_asset, monkeypatch):
    source, manifest_path, publish = linked_asset
    original_manifest = manifest_path.read_bytes()
    rename = os.rename
    with ExitStack() as handles:
        def edit_installed_file(old, new):
            nonlocal editor
            rename(old, new)
            if Path(new) == source:
                editor = handles.enter_context(open_editor_handle(source))

        editor = None
        monkeypatch.setattr(os, "rename", edit_installed_file)
        with pytest.raises(drawing_assets.PublicationUnconfirmed) as error:
            publish("refresh")
        editor.write(b"saved by active editor")
        editor.truncate()
    assert source.read_bytes() == b"saved by active editor"
    assert manifest_path.read_bytes() == original_manifest
    revision, = (source.parent / "revisions").iterdir()
    assert str(revision) in str(error.value)
    assert (revision / "held-source.3dm").read_bytes() == b"fixture width 800"


def test_edited_rollback_is_uncertain(linked_asset, monkeypatch):
    source, manifest_path, publish = linked_asset
    original_manifest = manifest_path.read_bytes()
    editor = open_editor_handle(source)
    replace = os.replace

    def fail_manifest(old, new):
        if Path(new) == manifest_path:
            editor.seek(0)
            editor.write(b"saved previous version")
            editor.truncate()
            editor.close()
            raise OSError("fixture manifest failure")
        return replace(old, new)

    with editor, monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_manifest)
        with pytest.raises(drawing_assets.PublicationUnconfirmed) as error:
            publish("refresh")
    assert source.read_bytes() == b"saved previous version"
    assert manifest_path.read_bytes() == original_manifest
    revision, = (source.parent / "revisions").iterdir()
    assert str(revision) in str(error.value)
    assert (revision / "previous-source.3dm").read_bytes() == b"fixture width 800"


def test_manifest_failure_can_retry(linked_asset, monkeypatch, fail_manifest):
    source, manifest_path, publish = linked_asset
    original, original_manifest = source.read_bytes(), manifest_path.read_bytes()

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_manifest)
        with pytest.raises(OSError, match="fixture manifest failure"):
            publish("refresh")
    assert source.read_bytes() == original
    assert manifest_path.read_bytes() == original_manifest
    result = publish("refresh")
    assert Path(result["model_path"]) == source
    published, = json.loads(manifest_path.read_bytes())["assets"]
    assert published["sha256"] == sha(source)


def drawing_package(library, package, filename, contents):
    dxf = b"drawing fixture"
    (package / "plan.dxf").write_bytes(dxf)
    description = {
        "source": {"asset_id": "chair"},
        "representations": [{"view": "plan", "scale": 50, "svg": filename, "dxf": "plan.dxf"}],
        "files": {filename: hashlib.sha256(contents).hexdigest(), "plan.dxf": hashlib.sha256(dxf).hexdigest()},
    }
    (package / "drawing.json").write_text(json.dumps(description), encoding="utf-8")
    manifest(library, "drawing_assets", {"asset_id": "chair", "package": package.name})
    server = FastMCP("Drawing package workflow")
    register(server, SimpleNamespace(
        DRAWING_LIBRARY_DIR=str(library), GENERATED_LIBRARY_DIR=str(library), DRAFTING_LIBRARY_DIR=str(library),
        drawing_asset_indexer=AssetLibraryIndexer(library, "drawing_assets", "drawing"),
        generated_asset_indexer=AssetLibraryIndexer(library, "generated_assets", "generated"),
    ))
    return server


def read_drawing(server):
    async def read():
        async with Client(server) as client:
            result = await client.read_resource("rhinobeyond://assets/chair/drawing/plan/50")
            return result[0].text

    return asyncio.run(read())


def test_drawing_hash_rechecked(tmp_path, call_tool):
    package = tmp_path / "chair"
    package.mkdir()
    filename = "architect-plan.svg"
    source = package / filename
    original = b"<svg>plan A</svg>"
    source.write_bytes(original)
    server = drawing_package(tmp_path, package, filename, original)

    assert read_drawing(server).encode() == original
    _, drawing = call_tool(server, "asset_00-search_list", asset_id="chair")
    assert drawing["package_dir"] == str(package)
    assert drawing["manifest"]["source"]["asset_id"] == "chair"
    assert audit_package(package)["status"] == "success"

    timestamps = source.stat()
    source.write_bytes(b"<svg>plan B</svg>")
    os.utime(source, ns=(timestamps.st_atime_ns, timestamps.st_mtime_ns))

    with pytest.raises(MCPError):
        read_drawing(server)
    assert audit_package(package)["status"] == "error"


def test_search_list_drawing_id_is_exclusive(tmp_path, call_tool):
    package = tmp_path / "chair"
    package.mkdir()
    server = drawing_package(tmp_path, package, "model.svg", b"<svg/>")

    response, drawing = call_tool(server, "asset_00-search_list", asset_id="chair")
    assert response.structured_content == drawing
    assert set(drawing) == {"package_dir", "manifest", "plan_svg_uri"}
    assert drawing["manifest"]["source"]["asset_id"] == "chair"
    assert drawing["plan_svg_uri"] == "rhinobeyond://assets/chair/drawing/plan/50"

    _, missing = call_tool(server, "asset_00-search_list", asset_id="unknown")
    assert missing == {"error_code": "asset_drawing_not_found", "message": "No stored drawing for this asset"}

    for filters in ({"query": "chair"}, {"category": ""}, {"limit": 10}, {"offset": 0}):
        response, error = call_tool(server, "asset_00-search_list", asset_id="chair", **filters)
        assert response.is_error and error["error_code"] == "invalid_arguments"

    # A missing optional drawing library and a damaged manifest have distinct outcomes.
    catalogue = tmp_path / "manifest.json"
    catalogue.unlink()
    _, missing = call_tool(server, "asset_00-search_list", asset_id="chair")
    assert missing == {"error_code": "asset_drawing_not_found", "message": "No stored drawing for this asset"}
    catalogue.write_text("{", encoding="utf-8")
    _, damaged = call_tool(server, "asset_00-search_list", asset_id="chair")
    assert damaged["error_code"] == "invalid_drawing_package"


def test_linked_drawing_rejected(tmp_path):
    library = tmp_path / "library"
    package = library / "chair"
    package.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "private.svg"
    contents = b"<svg>private drawing sentinel</svg>"
    sentinel.write_bytes(contents)
    link = package / "linked"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)

    try:
        server = drawing_package(library, package, "linked/private.svg", contents)
        with pytest.raises(MCPError, match="[Ll]inked|[Oo]utside") as response:
            read_drawing(server)
        assert contents.decode() not in str(response.value)
        audit = audit_package(package)
        assert audit["status"] == "error" and contents.decode() not in json.dumps(audit)
        assert sentinel.read_bytes() == contents
    finally:
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()


@pytest.mark.parametrize("failure", ["prior-owner", "malformed-manifest"])
def test_catalogue_sync_is_atomic(tmp_path, failure):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    database = tmp_path / "project.sqlite3"
    store = RhinoBeyondStore(database)
    dimensions = {"width": 100, "depth": 100, "height": 100}
    diagram = {"asset_id": "survey-symbol", "product": "Survey symbol", "file": "marker.svg",
               "dimensions_mm": dimensions}
    other = {"asset_id": "shared", "product": "Earlier project index", "file": "shared.3dm",
             "dimensions_mm": dimensions}
    store.sync_assets([diagram], library_id="diagram_assets")
    store.sync_assets([other], library_id="project_fixture")
    manifest(roots["RHINO_MCP_DIAGRAM_ASSET_DIR"], "diagram_assets", {**diagram, "product": "Replacement"})

    generated = roots["RHINO_MCP_GENERATED_ASSET_DIR"]
    if failure == "prior-owner":
        manifest(generated, "generated_assets", other)
        expected = "shared.*project_fixture.*generated_assets"
    else:
        generated.mkdir()
        (generated / "manifest.json").write_text('{"library_id":"generated_assets","assets":{}}', encoding="utf-8")
        expected = "Invalid assets list"

    def unexpected_bridge(*_args, **_kwargs):
        pytest.fail("Indexing must not contact Rhino")

    with pytest.raises(ValueError, match=expected):
        create_server(state_db=database, library_dirs={key: str(path) for key, path in roots.items()}, send=unexpected_bridge)

    reopened = RhinoBeyondStore(database)
    assert reopened.get_asset("survey-symbol", library_id="diagram_assets")["product"] == "Survey symbol"
    assert reopened.get_asset("shared", library_id="project_fixture")["product"] == "Earlier project index"
    assert reopened.get_asset("shared", library_id="generated_assets") is None


def test_library_results_are_reusable(tmp_path, monkeypatch, call_tool):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    assets = [{"asset_id": asset_id, "product": asset_id, "file": f"{asset_id}.{extension}",
               "dimensions_mm": {"width": 100, "depth": 10, "height": 100}}
              for asset_id, extension in (("chair-a", "svg"), ("chair-b", "3dm"))]
    manifest(roots["RHINO_MCP_DRAWING_ASSET_DIR"], "drawing_assets", *assets)
    manifest(roots["RHINO_MCP_DIAGRAM_ASSET_DIR"], "diagram_assets",
             {**assets[0], "asset_id": "diagram-a"})
    logic_dir = roots["RHINO_MCP_LIBRARY_DIR"]
    logic_dir.mkdir()
    metadata = {"logic_id": "design", "created_at": "authored date", "file": r"Z:\library\design.gh"}
    (logic_dir / "design.json").write_text(json.dumps(metadata), encoding="utf-8")

    def unexpected_bridge(*_args, **_kwargs):
        pytest.fail("Library queries must not contact Rhino")

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=unexpected_bridge).mcp
    with monkeypatch.context() as bound:
        bound.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
        _, logic = call_tool(server, "grasshopper_01-get_logic", logic_id="design")
    assert logic["metadata"] == metadata

    _, page = call_tool(server, "asset_00-search_list", limit=1)
    assert page["assets"] == [{"name": "chair-a", "category": "other", "volume_m3": None}]
    _, next_page = call_tool(server, "asset_00-search_list", limit=1, offset=page["next_offset"])
    assert next_page["assets"][0]["name"] == "chair-b"
    assert next_page["next_offset"] is None

    _, repository = call_tool(server, "asset_00-search_list", query="chair")
    expected_dimensions = {"chair-a": "2d", "chair-b": "3d"}
    assert repository["total"] == 2
    assert {asset["name"] for asset in repository["assets"]} == expected_dimensions.keys()
    for asset_id, dimension in expected_dimensions.items():
        _, filtered = call_tool(server, "asset_00-search_list", query="chair", asset_dimension=dimension)
        assert filtered["total"] == 1
        asset, = filtered["assets"]
        assert asset["name"] == asset_id
    for invalid in ({"asset_dimension": "model"}, {"limit": 0}, {"offset": -1}, {"max_width_mm": -10}):
        response, error = call_tool(server, "asset_00-search_list", **invalid)
        assert response.is_error and error["error_code"] == "invalid_arguments"
    _, result = call_tool(server, "diagram_04-search", field_groups=["dimensions"])
    diagram, = result["assets"]
    assert diagram["asset_id"] == "diagram-a"
    assert diagram["dimensions_mm"] == {"width": 100, "depth": 10, "height": 100}
    assert diagram["file_available"] is False
    _, details = call_tool(server, "diagram_01-get", asset_id=diagram["asset_id"], field_groups=["paths"])
    assert details["asset"]["file"] == "chair-a.svg"


def test_catalogue_search_applies_all_filters(tmp_path, call_tool):
    drawing = tmp_path / "drawing"
    generated = tmp_path / "generated"
    package = drawing / "chair-drawings"
    package.mkdir(parents=True)
    source = drawing / "chair.3dm"
    source.write_bytes(b"registered model fixture")
    files = {}
    for name in ("plan.svg", "plan.dxf"):
        output = package / name
        output.write_bytes(b"drawing fixture")
        files[name] = sha(output)
    (package / "drawing.json").write_text(json.dumps({
        "source": {"asset_id": "chair", "source_format": "3dm", "model_sha256": sha(source)},
        "files": files,
        "representations": [{"view": "plan", "scale": 50, "svg": "plan.svg", "dxf": "plan.dxf"}],
    }), encoding="utf-8")

    chair = {"asset_id": "chair", "product": "Chair", "file": source.name, "sha256": sha(source),
             "category": "seating", "drawing_package": package.name, "tags": ["organic-2026-09"],
             "dimensions_mm": {"width": 600, "depth": 500, "height": 825}, "volume_m3": 0.2475,
             "drawing_roles": ["plan"], "description": "Chair for work"}
    drawing_only = {"asset_id": "chair-elevation", "name": "Chair elevation", "file": "chair.svg",
                    "category": "seating", "dimensions_mm": {"width": 550, "depth": 0}}
    bad_dimensions = (None, {"width": "400"}, {"width": -1}, {"width": True})
    other_chairs = [
        {**drawing_only, "asset_id": f"invalid-chair-{index}", "dimensions_mm": dimensions}
        for index, dimensions in enumerate(bad_dimensions)
    ]
    estimated = {**drawing_only, "asset_id": "estimated-chair",
                 "spatial": {"bounds_source": "warehouse_model_estimate"}}
    manifest(drawing, "drawing_assets", chair, drawing_only, estimated, *other_chairs)
    manifest(generated, "generated_assets",
             {"asset_id": "chair", "name": "Superseded source", "file": "chair.glb",
              "category": "seating", "dimensions_mm": {"width": 700}},
             {"asset_id": "a-legacy", "product": "Stool", "file": "stool.obj", "category": "seating",
              "description": "Chair catalogue entry", "series": "office", "tags": ["organic-2026-09"]})
    (generated / "stool.obj").write_bytes(b"source fixture")
    server = FastMCP("Asset search workflow")
    register(server, SimpleNamespace(
        DRAFTING_LIBRARY_DIR=tmp_path / "drafting",
        drawing_asset_indexer=AssetLibraryIndexer(drawing, "drawing_assets", "drawing"),
        generated_asset_indexer=AssetLibraryIndexer(generated, "generated_assets", "generated"),
    ))

    response, exact = call_tool(server, "asset_00-search_list", query=" Chair ")
    assert response.structured_content == exact
    assert exact["total"] == 1
    registered, = exact["assets"]
    assert registered == {"name": "Chair", "category": "seating", "volume_m3": 0.2475}
    assert "asset_01-get tool" in exact["next_step_guide"] and "asset_02-place tool" in exact["next_step_guide"]
    _, excluded = call_tool(server, "asset_00-search_list", query="chair", asset_dimension="2d")
    assert excluded["total"] == 0

    _, found = call_tool(server, "asset_00-search_list", query=" OFFICE ORGANIC-2026-09 ", category=" Seating ")
    legacy, = found["assets"]
    assert legacy == {"name": "Stool", "category": "seating", "volume_m3": None}
    _, wrong = call_tool(server, "asset_00-search_list", query="office nonexistent")
    assert wrong["total"] == 0

    _, ranked = call_tool(server, "asset_00-search_list", query="chair organ", limit=1)
    assert ranked["total"] == 2
    assert [asset["name"] for asset in ranked["assets"]] == ["Chair"]
    _, following = call_tool(server, "asset_00-search_list", query="chair organ", limit=1, offset=ranked["next_offset"])
    assert [asset["name"] for asset in following["assets"]] == ["Stool"]
    assert following["next_offset"] is None

    _, fitted = call_tool(server, "asset_00-search_list", max_width_mm=600, max_depth_mm=500)
    assert [asset["name"] for asset in fitted["assets"]] == ["Chair", "Chair elevation"]
    _, height = call_tool(server, "asset_00-search_list", max_height_mm=824)
    assert height["total"] == 0
    _, narrow = call_tool(server, "asset_00-search_list", query="chair", max_width_mm=599)
    assert narrow["total"] == 0
    response, details = call_tool(server, "asset_01-get", name=" chAIR ")
    assert response.structured_content == details
    assert details["asset"] == {
        "asset_id": "chair", "name": "Chair", "product": "Chair", "category": "seating",
        "asset_dimension": "3d", "model_status": "ready", "2d_ready": True, "3d_ready": True,
        "dimensions_mm": {"width": 600, "depth": 500, "height": 825}, "volume_m3": 0.2475,
        "drawing_roles": ["plan"], "description": "Chair for work", "tag": ["organic-2026-09"],
    }
    assert "asset_02-place tool" in details["next_step_guide"]

    source.write_bytes(b"edited model fixture")
    _, stale = call_tool(server, "asset_01-get", asset_id="chair")
    assert stale["asset"]["model_status"] == "needs_refresh"
    assert stale["asset"]["2d_ready"] and stale["asset"]["3d_ready"]
    assert "asset_03-refresh tool" in stale["next_step_guide"]

    (package / "plan.dxf").unlink()
    _, missing_dxf = call_tool(server, "asset_01-get", asset_id="chair")
    assert not missing_dxf["asset"]["2d_ready"] and missing_dxf["asset"]["3d_ready"]
    assert "asset_03-refresh tool" in missing_dxf["next_step_guide"]


def test_get_ambiguous_name_and_invalid_selectors(tmp_path, call_tool):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    manifest(roots["RHINO_MCP_DRAWING_ASSET_DIR"], "drawing_assets",
             {"asset_id": "chair-a", "product": "Armchair", "category": "seating", "file": "chair.svg"},
             {"asset_id": "chair-b", "name": "armchair", "category": "other", "file": "chair-b.3dm"})

    def unexpected_bridge(*_args, **_kwargs):
        pytest.fail("Asset lookup must not contact Rhino")

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=unexpected_bridge).mcp

    response, result = call_tool(server, "asset_01-get", name=" ArmChair ")
    assert response.is_error and response.structured_content == result
    assert "status" not in result and result["error_code"] == "asset_name_ambiguous"
    assert result["matches"] == [
        {"asset_id": "chair-a", "name": "Armchair", "category": "seating"},
        {"asset_id": "chair-b", "name": "armchair", "category": "other"},
    ]
    for invalid in ({}, {"name": "Armchair", "asset_id": "chair-a"}, {"asset_id": "chair-a", "field_groups": ["paths"]}):
        response, result = call_tool(server, "asset_01-get", **invalid)
        assert response.is_error and result["error_code"] == "invalid_arguments"
    response, result = call_tool(server, "asset_01-get", name="Arm")
    assert response.is_error and result["error_code"] == "asset_not_found"


@pytest.mark.parametrize(("root_variable", "library", "replace_existing"), [
    ("RHINO_MCP_DRAWING_ASSET_DIR", "drawing_assets", True),
    ("RHINO_MCP_GENERATED_ASSET_DIR", "generated_assets", False),
])
def test_source_only_asset_requires_conversion(tmp_path, call_tool, root_variable, library, replace_existing):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    drawing = roots[root_variable]
    manifest(drawing, library, {
        "asset_id": "legacy-chair", "product": "Legacy chair", "file": "chair.obj",
        "dimensions_mm": {"width": 600, "depth": 300, "height": 450},
    })
    (drawing / "chair.obj").write_bytes(b"source fixture")

    def unexpected_bridge(*_args, **_kwargs):
        pytest.fail("A source-only asset cannot be placed")

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=unexpected_bridge).mcp
    _, found = call_tool(server, "asset_01-get", asset_id="legacy-chair")
    _, rejected = call_tool(server, "asset_02-place", asset_id="legacy-chair", space="ModelSpace")
    assert found["asset"]["conversion_target"] == rejected["conversion_target"] == "3dm"
    assert "next_tool" not in found["asset"] and "next_tool" not in rejected
    assert "asset_04-register tool" in rejected["next_step_guide"] == found["next_step_guide"]
    assert ("replace_existing=true" in rejected["next_step_guide"]) == replace_existing
    assert rejected["mutation_state"] == "not_started"


def test_3d_placement_requires_floor_before_contacting_bridge(tmp_path, call_tool):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    drawing = roots["RHINO_MCP_DRAWING_ASSET_DIR"]
    manifest(drawing, "drawing_assets", {"asset_id": "chair", "file": "chair.3dm"})
    (drawing / "chair.3dm").write_bytes(b"model fixture")

    def unexpected_bridge(*_args, **_kwargs):
        pytest.fail("Missing floor must be rejected before contacting Rhino")

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=unexpected_bridge).mcp
    _, result = call_tool(server, "asset_02-place", asset_id="chair", space="ModelSpace")
    assert result["error_code"] == "asset_floor_required"
    assert result["mutation_state"] == "not_started"
    _, rejected = call_tool(server, "asset_02-place", asset_id="chair", floor="2F",
                            space="PageSpace", layout_id="00000000-0000-0000-0000-000000000001")
    assert rejected["error_code"] == "invalid_placement_destination" and not rejected["mutation_applied"]


def test_3d_placement_rejects_bridge_without_floor_support(tmp_path, call_tool):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    drawing = roots["RHINO_MCP_DRAWING_ASSET_DIR"]
    manifest(drawing, "drawing_assets", {"asset_id": "chair", "file": "chair.3dm"})
    (drawing / "chair.3dm").write_bytes(b"model fixture")

    def bridge(payload, **_):
        assert json.loads(payload)["type"] == "get_rhino_context"
        return json.dumps({"status": "success", "capabilities": {"drawing_asset_linked": 1}})

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=bridge).mcp
    _, result = call_tool(server, "asset_02-place", asset_id="chair", floor="", space="ModelSpace")
    assert result["error_code"] == "asset_floor_unsupported"
    assert result["mutation_state"] == "not_started"


@pytest.mark.parametrize("floor", ["", "2F"])
def test_3d_placement_sends_the_instance_floor(tmp_path, call_tool, floor):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    drawing = roots["RHINO_MCP_DRAWING_ASSET_DIR"]
    source = drawing / "chair.3dm"
    manifest(drawing, "drawing_assets", {"asset_id": "chair", "file": source.name})
    source.write_bytes(b"model fixture")

    def bridge(payload, **_):
        request = json.loads(payload)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {
                "drawing_asset_linked": 1, "drawing_asset_instance_floor": 1, "asset_placement_space": 1,
            }})
        assert request["type"] == "place_drawing_asset"
        assert request["floor"] == floor
        assert request["space"] == "ModelSpace" and "layout_id" not in request
        assert request["file_path"] == str(source)
        assert "floor" not in request["metadata"]
        return json.dumps({
            "status": "success", "object_guid": "instance-guid", "definition_created": True, "space": "ModelSpace",
            "definition_refreshed": True, "affected_existing_instances": 1, "mutation_state": "completed",
        })

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=bridge).mcp
    response, result = call_tool(server, "asset_02-place", asset_id="chair", floor=floor, space="ModelSpace")
    assert response.structured_content == result == {
        "status": "executed", "rhino_guid": "instance-guid", "definition_refreshed": True, "space": "ModelSpace",
        "affected_existing_instances": 1, "mutation_state": "completed",
    }


@pytest.mark.parametrize(("tool", "root_variable", "library"), [
    ("asset_02-place", "RHINO_MCP_DRAWING_ASSET_DIR", "drawing_assets"),
    ("diagram_03-place", "RHINO_MCP_DIAGRAM_ASSET_DIR", "diagram_assets"),
])
@pytest.mark.parametrize("space", ["ModelSpace", "PageSpace"])
def test_2d_and_diagram_placement_omit_floor(tmp_path, call_tool, tool, root_variable, library, space):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    root = roots[root_variable]
    manifest(root, library, {"asset_id": "marker", "file": "marker.svg",
                             "dimensions_mm": {"width": 20, "depth": 1, "height": 30}})
    (root / "marker.svg").write_bytes(b"<svg/>")
    requests = []
    destination = {"space": space}
    if space == "PageSpace":
        destination["layout_id"] = "00000000-0000-0000-0000-000000000001"

    def bridge(payload, **_):
        request = json.loads(payload)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"asset_placement_space": 1}})
        requests.append(request)
        return json.dumps({"status": "success", "object_guid": "marker-guid", "mutation_state": "completed",
                           **destination})

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=bridge).mcp
    _, result = call_tool(server, tool, asset_id="marker", **destination, x=12, y=15, z=2,
                          rotation_degrees=30, scale=0.5)
    assert {key: result[key] for key in destination} == destination
    assert ("layout_id" in result) == (space == "PageSpace")
    if tool == "asset_02-place":
        assert result["status"] == "executed" and result["rhino_guid"] == "marker-guid"
        _, rejected = call_tool(server, tool, asset_id="marker", floor="", **destination)
        assert rejected["error_code"] == "asset_floor_not_applicable"
        assert rejected["mutation_state"] == "not_started"
    else:
        assert result["status"] == "executed" and result["object_guid"] == "marker-guid"
    request, = requests
    assert {key: request[key] for key in destination} == destination
    assert request["position"] == [12, 15, 2] and request["rotation_degrees"] == 30 and request["scale"] == 0.5
    assert request["type"] == ("place_diagram_asset" if library == "diagram_assets" else "place_drawing_asset")
    assert Path(request["file_path"]).resolve() == (root / "marker.svg").resolve()
    assert "floor" not in request and "floor" not in request["metadata"]


def test_diagram_preflight_preserves_rejection(tmp_path, call_tool):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    root = roots["RHINO_MCP_DIAGRAM_ASSET_DIR"]
    manifest(root, "diagram_assets", {"asset_id": "marker", "file": "marker.svg",
                                     "dimensions_mm": {"width": 20, "depth": 1, "height": 30}})
    source = root / "marker.svg"
    source.write_bytes(b"<svg/>")
    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots,
                           send=lambda *_args, **_kwargs: pytest.fail("Unexpected Rhino request")).mcp
    source.unlink()

    for asset_id, code in (("unknown", "asset_not_found"), ("marker", "asset_file_missing")):
        response, rejected = call_tool(server, "diagram_03-place", asset_id=asset_id, space="ModelSpace")
        assert response.is_error
        assert rejected["error_code"] == code
        assert rejected["mutation_state"] == "not_started" and rejected["mutation_applied"] is False


def test_stale_placement_returns_refresh(tmp_path, call_tool):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    drawing = roots["RHINO_MCP_DRAWING_ASSET_DIR"]
    manifest(drawing, "drawing_assets", {"asset_id": "chair", "file": "chair.3dm", "sha256": "old"})
    (drawing / "chair.3dm").write_bytes(b"edited")

    def bridge(payload, **_):
        if json.loads(payload)["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {
                "drawing_asset_linked": 1, "drawing_asset_instance_floor": 1, "asset_placement_space": 1,
            }})
        return json.dumps({"status": "error", "error_code": "asset_needs_refresh",
                           "message": "Source changed", "mutation_state": "not_started"})

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=bridge).mcp
    _, result = call_tool(server, "asset_02-place", asset_id="chair", floor="2F", space="ModelSpace")
    assert "asset_03-refresh tool" in result["next_step_guide"] and result["mutation_state"] == "not_started"


def test_pat_asset_uses_hatch_tool_without_placement(tmp_path, call_tool):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    drawing = roots["RHINO_MCP_DRAWING_ASSET_DIR"]
    manifest(drawing, "drawing_assets", {"asset_id": "hatch", "name": "Hatch", "file": "pattern.PAT"})
    (drawing / "pattern.PAT").write_bytes(b"*FIXTURE, Test hatch\n0,0,0,0,1\n")
    requests = []

    def bridge(payload, **_):
        request = json.loads(payload)
        requests.append(request)
        return json.dumps({"status": "success"})

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=bridge).mcp
    _, details = call_tool(server, "asset_01-get", name="Hatch")
    _, rejected = call_tool(server, "asset_02-place", asset_id=details["asset"]["asset_id"], space="ModelSpace")
    assert requests == []
    assert not details["asset"]["2d_ready"] and not details["asset"]["3d_ready"]
    assert rejected["error_code"] == "asset_requires_hatch_import" and rejected["mutation_applied"] is False
    assert rejected["next_step_guide"] == details["next_step_guide"]
    assert "drawing_04-import_hatches tool" in rejected["next_step_guide"]

    _, imported = call_tool(server, "drawing_04-import_hatches", asset_id="hatch")
    assert imported["status"] == "executed"
    assert requests == [{"type": "import_hatch_patterns", "file_path": str(drawing / "pattern.PAT")}]


@pytest.mark.parametrize("native_outcome", ["refused", "timeout", "partial", "incomplete_success", "old_bridge", "wrong_destination"])
def test_placement_preserves_recovery_evidence(tmp_path, call_tool, native_outcome):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    drawing = roots["RHINO_MCP_DRAWING_ASSET_DIR"]
    manifest(drawing, "drawing_assets", {"asset_id": "marker", "file": "marker.svg"})
    (drawing / "marker.svg").write_bytes(b"<svg/>")
    requests = []

    def bridge(payload, **_):
        request = json.loads(payload)
        requests.append(request["type"])
        if request["type"] == "get_rhino_context":
            capabilities = {} if native_outcome == "old_bridge" else {"asset_placement_space": 1}
            return json.dumps({"status": "success", "capabilities": capabilities})
        if native_outcome == "wrong_destination":
            return json.dumps({"status": "success", "object_guid": "placed-instance", "space": "PageSpace"})
        if native_outcome == "refused":
            raise ConnectionRefusedError
        if native_outcome == "timeout":
            raise TimeoutError
        if native_outcome == "incomplete_success":
            return json.dumps({"status": "success", "mutation_state": "completed"})
        return json.dumps({"status": "error", "mutation_state": "partial", "object_guid": "placed-instance",
                           "definition_refreshed": True, "affected_existing_instances": 1,
                           "imported_guids": ["placed-instance"]})

    server = create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=bridge).mcp
    response, result = call_tool(server, "asset_02-place", asset_id="marker", space="ModelSpace")
    expected = ["get_rhino_context"]
    if native_outcome != "old_bridge":
        expected.append("place_drawing_asset")
    assert requests == expected and response.structured_content == result and result["status"] == "error"
    if native_outcome == "old_bridge":
        assert result["error_code"] == "asset_space_unsupported"
        assert result["mutation_state"] == "not_started" and result["mutation_applied"] is False
        return
    if native_outcome == "refused":
        assert result["error_code"] == "asset_placement_not_started"
        assert result["mutation_state"] == "not_started" and result["mutation_applied"] is False
        return

    assert result["error_code"] == "asset_placement_unconfirmed"
    assert result["mutation_applied"] is None and result["requires_reconciliation"] is True
    assert "before retrying" in result["next_step_guide"]
    if native_outcome == "partial":
        assert result["mutation_state"] == "partial" and result["rhino_guid"] == "placed-instance"
        assert result["imported_guids"] == ["placed-instance"] and result["affected_existing_instances"] == 1
        assert "placed-instance" in result["next_step_guide"] and "Layouts" in result["next_step_guide"]
    elif native_outcome == "wrong_destination":
        assert result["mutation_state"] == "unknown" and result["rhino_guid"] == "placed-instance"
        assert "space" not in result and "layout_id" not in result
    else:
        assert result["mutation_state"] == "unknown" and "rhino_guid" not in result


def test_preparation_status_returns_next_stage(tmp_path):
    job = tmp_path / "preparation"
    job.mkdir()
    output = job / "inspected.3dm"
    script = job / "inspect.cs"
    report = job / "inspect.json"
    output.write_bytes(b"inspected fixture")
    script.write_bytes(b"script fixture")
    report.write_text(json.dumps({"schema": SCHEMA, "status": "passed", "stage": "inspect", "operation_id": "fixture",
                                  "source_sha256": "source-hash", "summary": {"file": str(output), "sha256": sha(output)}}), encoding="utf-8")
    record = {"schema": SCHEMA, "job_dir": str(job), "source_sha256": "source-hash", "state": "inspected",
              "stages": {"inspect": {"operation_id": "fixture", "output_sha256": sha(output),
                                     "report_sha256": sha(report), "script_sha256": sha(script)}}}
    record_path = job / "job.json"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    def unexpected_bridge(*_args, **_kwargs):
        pytest.fail("Status cannot rerun Rhino")

    inspected = prepare(stage="status", job_dir=str(job), artifact_dir=tmp_path, sender=unexpected_bridge)
    assert inspected["state"] == "inspected" and inspected["next_stage"] == "verify"
    assert inspected["review_targets"]["inspected_sha256"] == sha(output)

    record["state"] = "running"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    pending = prepare(stage="status", job_dir=str(job), artifact_dir=tmp_path, sender=unexpected_bridge)
    assert pending["next_stage"] is None and pending["requires_reconciliation"] is True


@pytest.mark.parametrize(("receipt", "state", "cause", "unconfirmed"), [
    ({"status": "error", "message": "Rhino importer rejected the source file " + "detail " * 500,
      "error_trace": "internal stack trace sentinel"}, "failed", "Rhino importer rejected the source file", False),
    ({"status": "error", "message": "Native result capture failed", "result_error": "Native receipt could not be captured",
      "mutation_state": "unknown"}, "unconfirmed", "Native receipt could not be captured", True),
])
def test_preparation_status_reports_saved_failure(tmp_path, receipt, state, cause, unconfirmed):
    source = tmp_path / "source.3dm"
    source.write_bytes(b"source fixture")
    calls = []

    def bridge(raw, **_options):
        assert json.loads(raw)["type"] == "execute"
        calls.append(raw)
        return json.dumps(receipt)

    failed = prepare(stage="inspect", source_file=str(source), artifact_dir=tmp_path, sender=bridge)
    replay = prepare(stage="status", job_dir=failed["job_dir"], artifact_dir=tmp_path, sender=bridge)
    assert failed == replay
    assert replay["status"] == "error" and replay["state"] == state
    assert replay["requires_reconciliation"] is unconfirmed and replay["next_stage"] is None
    assert cause in replay["message"] and "job.json" in replay["message"] and "job_dir" in replay["message"]
    assert "internal stack trace sentinel" not in replay["message"] and len(replay["message"]) < 1000
    assert "execution" not in replay

    with pytest.raises(ValueError, match="Stage requires a completed inspected/edited copy"):
        prepare(stage="verify", job_dir=failed["job_dir"], artifact_dir=tmp_path, sender=bridge)
    assert len(calls) == 1
