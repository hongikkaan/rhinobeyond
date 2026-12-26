"""Exercise fetch-assets with an offline CLI and disposable libraries."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

from render_tool_declarations import ROOT, isolated_environment


GENERATED_ENV = "RHINO_MCP_GENERATED_ASSET_DIR"
COMMUNITY_ENVS = ("RHINO_MCP_DRAWING_ASSET_DIR", "RHINO_MCP_DIAGRAM_ASSET_DIR")
BUNDLE = ROOT / "asset/models/GeneratedAssetfiles"

# Fail even if the command catches the network request's exception.
NO_NETWORK = """
import sys

def offline(event, args):
    if event.startswith("socket."):
        raise SystemExit(f"unexpected network access: {event}")

sys.addaudithook(offline)
"""


def _fetch(environment, tmp_path, *options):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c",
         NO_NETWORK + '\nfrom rhinobeyond.cli import main\nraise SystemExit(main())',
         "fetch-assets", *options],
        cwd=tmp_path, env=environment, capture_output=True, text=True, encoding="utf8",
        timeout=45,
    )


def _libraries(tmp_path, assets):
    env = isolated_environment(tmp_path / "state")
    for key in COMMUNITY_ENVS:
        (Path(env[key]) / "manifest.json").write_text('{"assets": []}', encoding="utf8")
    destination = Path(env[GENERATED_ENV])
    manifest = destination / "manifest.json"
    manifest.write_text(json.dumps({"assets": assets}), encoding="utf8")
    return env, destination, manifest


def _assets():
    return json.loads((BUNDLE / "manifest.json").read_text(encoding="utf8"))["assets"]


_ASSET_FILES = ("file", "contract_file")


@pytest.mark.parametrize(("model_state", "sidecar_state"), [
    ("missing", "present"),
    ("present", "missing"),
    ("missing", "missing"),
    ("corrupt", "present"),
    ("present", "corrupt"),
    ("corrupt", "corrupt"),
])
def test_repair_invalid_files(tmp_path, model_state, sidecar_state):
    original = _assets()[0]
    asset = {**original, "file": "custom/renamed.glb",
             "contract_file": "custom/renamed.almond.json"}
    env, destination, manifest = _libraries(tmp_path, [asset])
    before = manifest.read_bytes()
    unrelated = destination / "custom/user-model.glb"
    unrelated.parent.mkdir()
    unrelated.write_bytes(b"user data")
    untouched = {}
    for key, state in zip(_ASSET_FILES, (model_state, sidecar_state), strict=True):
        file = destination / asset[key]
        if state == "corrupt":
            file.write_bytes(b"bad asset")
        if state == "present":
            file.write_bytes((BUNDLE / original[key]).read_bytes())
            untouched[file] = file.stat().st_mtime_ns

    result = _fetch(env, tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    for key, field in zip(_ASSET_FILES, ("sha256", "contract_sha256"), strict=True):
        expected = asset[field]
        assert sha256((destination / asset[key]).read_bytes()).hexdigest().upper() == expected
    assert {file: file.stat().st_mtime_ns for file in untouched} == untouched
    assert unrelated.read_bytes() == b"user data"
    assert manifest.read_bytes() == before


@pytest.mark.parametrize("option", ["--report-only", "--no-download"])
def test_report_keeps_files(tmp_path, option):
    asset = _assets()[0]
    env, destination, manifest = _libraries(tmp_path, [asset])
    model = destination / asset["file"]
    model.parent.mkdir()
    model.write_bytes(b"old content")
    original_manifest = manifest.read_bytes()

    result = _fetch(env, tmp_path, option)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "hash-mismatch" in result.stdout
    assert str(Path(asset["contract_file"])) in result.stdout
    assert "recorded source: " + asset["download_url"] in result.stdout
    assert "recorded source: " + asset["contract_download_url"] in result.stdout
    assert model.read_bytes() == b"old content"
    assert not (destination / asset["contract_file"]).exists()
    assert set(destination.iterdir()) == {manifest, model.parent}
    assert manifest.read_bytes() == original_manifest


def test_verify_checkout_bundle(tmp_path):
    env, _, _ = _libraries(tmp_path, [])
    env[GENERATED_ENV] = str(BUNDLE)

    result = _fetch(env, tmp_path, "--verbose")

    assert result.returncode == 0, result.stdout + result.stderr
    assert len(_assets()) == 50
    assert sum(line.startswith("  ok ") for line in result.stdout.splitlines()) == 50
    assert "restored" not in result.stdout


@pytest.mark.parametrize("old_model", [None, b"keep original bytes"])
def test_repair_rolls_back(tmp_path, old_model):
    asset = _assets()[0]
    env, destination, _ = _libraries(tmp_path, [asset])
    model = destination / asset["file"]
    sidecar = destination / asset["contract_file"]
    sidecar.mkdir(parents=True)
    retained = sidecar / "user-notes.txt"
    retained.write_bytes(b"keep directory contents")
    if old_model is not None:
        model.write_bytes(old_model)

    result = _fetch(env, tmp_path)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "repair failed" in result.stdout
    assert retained.read_bytes() == b"keep directory contents"
    if old_model is None:
        assert set(model.parent.iterdir()) == {sidecar}
    else:
        assert model.read_bytes() == old_model
        assert set(model.parent.iterdir()) == {model, sidecar}


def test_report_community_model(tmp_path):
    env, destination, _ = _libraries(tmp_path, [])
    community = Path(env[COMMUNITY_ENVS[0]])
    url = "https://example.test/warehouse/model"
    (community / "manifest.json").write_text(json.dumps({"assets": [{
        "asset_id": "community", "file": "models/asset.skp", "warehouse_url": url,
    }]}), encoding="utf8")

    result = _fetch(env, tmp_path)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "download from: " + url in result.stdout
    assert "models/asset.skp" in result.stdout
    assert not (community / "models").exists()
    assert not (destination / "models").exists()
