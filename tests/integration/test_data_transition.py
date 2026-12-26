"""Synthetic storage only. Never bind a document or open the desktop user's home."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    assert tmp_path.is_absolute() and not any(tmp_path.iterdir())
    for key in tuple(os.environ):
        if key.startswith(("RHINO_MCP_", "RHINOBEYOND_", "ALMOND_")):
            monkeypatch.delenv(key)
    for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_DATA_HOME", "APPDATA", "TEMP", "TMP"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.syspath_prepend(str(ROOT / "src/runtime"))
    monkeypatch.syspath_prepend(str(ROOT / "src/mcp"))
    monkeypatch.chdir(tmp_path)
    from rhinobeyond import paths
    assert paths.user_data_dir().resolve().is_relative_to(tmp_path.resolve())
    return tmp_path


def test_existing_project_never_creates_a_second_database(isolated):
    from project import project_paths
    from data_transition import transition

    model = isolated / "샘플 1.3dm"
    model.write_bytes(b"fixture")
    old, new = isolated / ".almond", isolated / ".rhinobeyond"
    assert transition(old, new) == "absent"
    old.mkdir()
    (old / "scene.sqlite3").write_bytes(b"existing")
    with pytest.raises(ValueError, match="Previous project"):
        project_paths(model, create=True)
    assert not new.exists()
    new.mkdir()
    with pytest.raises(ValueError, match="Conflicting"):
        transition(old, new)
    with pytest.raises(ValueError, match="Previous project"):
        project_paths(model, create=True)
    assert not any(new.iterdir())


def test_library_locations_and_overrides(isolated, monkeypatch):
    from rhinobeyond import paths
    from library_paths import bound_library_dirs

    home = paths.user_data_dir()
    previous = home.with_name("Almond")
    monkeypatch.setattr(paths, "_repo_dir", lambda _: None)
    for key, name in paths.LIBRARY_DIRS.items():
        source = previous / name
        source.mkdir(parents=True)
        (source / "fixture").write_bytes(b"linked")
        with pytest.raises(ValueError, match=key):
            paths.resolve_dir(key)
        with pytest.raises(ValueError, match=key):
            bound_library_dirs()
        monkeypatch.setenv(key, str(source))
        assert paths.resolve_dir(key) == bound_library_dirs()[key] == str(source)
    state = previous / "almond_state.sqlite3"
    state.write_bytes(b"state")
    with pytest.raises(ValueError, match=paths.STATE_DB_ENV):
        paths.resolve_state_db()
    monkeypatch.setenv(paths.STATE_DB_ENV, str(state))
    assert paths.resolve_state_db() == str(state)
    assert not home.exists()
    home.mkdir()
    (home / "DrawingAssetfiles").mkdir()
    monkeypatch.delenv("RHINO_MCP_DRAWING_ASSET_DIR")
    with pytest.raises(ValueError, match="Existing data"):
        bound_library_dirs()
    assert (previous / "DrawingAssetfiles/fixture").read_bytes() == b"linked"


def test_new_defaults(isolated, monkeypatch):
    from rhinobeyond import paths, __version__
    from library_paths import bound_library_dirs
    from project import project_paths

    monkeypatch.setattr(paths, "_repo_dir", lambda _: None)
    defaults = bound_library_dirs()
    home = paths.user_data_dir()
    assert home.name == "RhinoBeyond"
    for key, name in paths.LIBRARY_DIRS.items():
        expected = home / name
        if name in ("GeneratedAssetfiles", "Draftingfiles"):
            expected = expected / "releases" / __version__
        assert paths.resolve_dir(key, access=paths.LibraryAccess.READ_ONLY) == defaults[key] == str(expected)
    assert not home.exists()
    assert paths.resolve_state_db() == str(home / "rhinobeyond_state.sqlite3")
    model = isolated / "new.3dm"
    model.touch()
    assert project_paths(model, create=True)["state_db"] == str(isolated / ".rhinobeyond/scene.sqlite3")


@pytest.mark.parametrize("evidence", ["scene.sqlite3-wal", "scene.sqlite3-shm", "scene.sqlite3-journal",
                                     ".sessions/a/native.json", "unidentified.lock", "workspace-rename.json", "DB"])
def test_uncertain_state_never_publishes(isolated, evidence):
    from data_transition import transition
    old = isolated / ".almond"
    new = isolated / "review/.rhinobeyond"
    new.parent.mkdir()
    item = old / evidence
    item.parent.mkdir(parents=True)
    item.touch()
    (old / "scene.sqlite3").write_bytes(b"fixture")
    with pytest.raises(ValueError):
        transition(old, new, stage=True)
    assert item.exists() and not any(new.parent.iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive handle and rename")
def test_stage_preserves_model_file_plan_and_history(isolated):
    from data_transition import transition
    from rhinobeyond.retrieval_store import RhinoBeyondStore

    old = isolated / ".almond"
    new = isolated / "review/.rhinobeyond"
    new.parent.mkdir()
    model = isolated / "시험.3dm"
    model.write_bytes(b"untouched")
    database = old / "scene.sqlite3"
    store = RhinoBeyondStore(database)
    store.upsert_project_file(model.name)
    pid = store.create_plan(title="keep .almond", file_name=[model.name])["plan_id"]
    with store._connect() as db:
        fid = db.execute("SELECT file_id FROM project_files").fetchone()[0]
        directory = f".almond/produced/{fid}/{pid}"
        (isolated / directory / "02").mkdir(parents=True)
        (isolated / directory / "02/도면.txt").write_bytes(b"drawing")
        db.execute("UPDATE generation_plans SET artifact_dir=?, version_no=2", (directory,))
        db.execute("UPDATE plan_versions SET artifact_dir=?", (directory + "/01",))
        db.execute("INSERT INTO plan_versions(plan_id, version_no, artifact_dir, output_refs_json, "
                   "created_at, updated_at) VALUES (?,2,?,?,'before','before')",
                   (pid, directory + "/02", json.dumps(["layout: .almond", "file: " + directory + "/02/도면.txt"])))
    before = database.read_bytes()
    (old / ".sessions").mkdir()
    lock = old / ".sessions/store.lock"
    lock.touch()
    assert transition(old, new) == "review-required"
    assert not any(new.parent.iterdir())
    with lock.open("rb"), pytest.raises(OSError):
        transition(old, new, stage=True)
    with database.open("rb"), pytest.raises(OSError):
        transition(old, new, stage=True)
    assert transition(old, new, stage=True) == "staged-for-review"
    assert lock.exists() and not (new / ".sessions/store.lock").exists()
    assert database.read_bytes() == before and model.read_bytes() == b"untouched"
    with closing(sqlite3.connect((new / "scene.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT file_id, file_name FROM project_files").fetchall() == [(fid, model.name)]
        assert db.execute("SELECT plan_id, file_name FROM generation_plan_files").fetchall() == [(pid, model.name)]
        assert db.execute("SELECT plan_id, title, version_no FROM generation_plans").fetchall() == [(pid, "keep .almond", 2)]
        history, current = db.execute("SELECT artifact_dir, output_refs_json FROM plan_versions ORDER BY version_no")
        assert history[0] == directory + "/01"
        assert current[0] == f".rhinobeyond/produced/{fid}/{pid}/02"
        assert json.loads(current[1]) == ["layout: .almond", "file: " + current[0] + "/도면.txt"]
        assert (new.parent / current[0] / "도면.txt").read_bytes() == b"drawing"
    staged = (new / "scene.sqlite3").read_bytes()
    with pytest.raises(ValueError, match="Conflicting"):
        transition(old, new, stage=True)
    assert staged == (new / "scene.sqlite3").read_bytes()


def test_original_pack_and_new_exchange(isolated):
    from rhinobeyond.asset import exchange, legacy_format
    from rhinobeyond.asset.asset_passport import audit_library, embed_passport, read_embedded_passport, read_glb_chunks

    library = ROOT / "asset/models/GeneratedAssetfiles"
    result = audit_library(library)
    assert result["checked"] == 50 and result["failures"] == []
    assert exchange.material_id_from_name("ALMOND::wood") == "wood"
    assert exchange.material_name("wood") == "RHINOBEYOND::wood"
    with pytest.raises(ValueError, match="Conflicting"):
        legacy_format.read_identity({"almond": {"asset_id": "a"}, "rhinobeyond": {"asset_id": "b"}})
    original = library / "models/gen-bed-double-1.glb"
    data = original.read_bytes()
    passport = read_embedded_passport(data)
    model, sidecar = exchange.contract_paths(isolated, "copy")
    assert sidecar.name == "copy.rhinobeyond.json"
    model.write_bytes(embed_passport(data, passport))
    assert read_embedded_passport(model) == passport
    chunks = read_glb_chunks(model.read_bytes())
    assert chunks[1:] == read_glb_chunks(data)[1:]
    gltf = json.loads(chunks[0][1])
    assert "almond" not in gltf["asset"]["extras"]
    assert all("almond" not in node["extras"] for node in gltf["nodes"])
    assert all(m["name"].startswith("RHINOBEYOND::") for m in gltf["materials"])
    assert hashlib.sha256(model.read_bytes()).digest() != hashlib.sha256(data).digest()
    assert original.read_bytes() == data
    (isolated / "copy.almond.json").touch()
    with pytest.raises(ValueError, match="Original pack"):
        exchange.contract_paths(isolated, "copy")
    compile(exchange.blender_export_script("copy", "chair", str(isolated)), "<export>", "exec")


def test_linked_or_traversing_data_rejected(isolated):
    from data_transition import transition
    source = isolated / ".almond"
    source.mkdir()
    target = isolated / ".rhinobeyond"
    with pytest.raises(ValueError, match="absolute local"):
        transition(isolated / "other/../.almond", target)
    (source / "scene.sqlite3").write_bytes(b"fixture")
    os.link(source / "scene.sqlite3", isolated / "alias")
    with pytest.raises(ValueError, match="Unsupported storage"):
        transition(source, target)
    assert not target.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows exclusive handle and rename")
def test_failed_copy_never_replaces_source_or_publishes(isolated, monkeypatch):
    import data_transition
    source = isolated / ".almond"
    source.mkdir()
    database = source / "scene.sqlite3"
    database.write_bytes(b"fixture")
    target = isolated / "review/.rhinobeyond"
    target.parent.mkdir()

    def fail_copy(_, dest):
        dest.write(b"partial")
        raise OSError("simulated interruption")

    monkeypatch.setattr(data_transition.shutil, "copyfileobj", fail_copy)
    with pytest.raises(OSError, match="interruption"):
        data_transition.transition(source, target, stage=True)
    assert database.read_bytes() == b"fixture" and not target.exists()
    with pytest.raises(ValueError, match="empty review"):
        data_transition.transition(source, target, stage=True)


def test_new_model_contract_hashes(isolated):
    from rhinobeyond.asset import exchange
    from rhinobeyond.asset.generation.build_generated_assets import load_material_colours, normalise

    library = ROOT / "asset/models/GeneratedAssetfiles"
    catalogue = json.loads((library / "catalogue.json").read_text(encoding="utf-8"))
    asset = next(item for item in catalogue["assets"] if item["asset_id"] == "gen-bed-double-1")
    original = library / "models/gen-bed-double-1.glb"
    result = normalise(asset, original, isolated / "models", load_material_colours(), {})
    assert result["contract_file"].endswith(".rhinobeyond.json")
    for member, digest in (("file", "sha256"), ("contract_file", "contract_sha256")):
        assert hashlib.sha256((isolated / result[member]).read_bytes()).hexdigest().upper() == result[digest]
    contract = exchange.load_contract(isolated / result["contract_file"])
    assert contract["asset_id"] == asset["asset_id"]
    assert contract["passport"] == result["passport"]
    assert result["download_url"] == result["contract_download_url"] == ""
