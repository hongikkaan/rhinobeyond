"""Verify Grasshopper discovery and bound execution through public stdio."""
import asyncio
import json
from pathlib import Path
import zlib

from render_tool_declarations import open_stdio, stdio_parameters


BAKED_CURVE = "2faf94c7-35d0-42ec-a45a-946ab034e150"


def make_capsule(params, capsule_id, *, capability="generate", audited=True):
    directory = Path(params.env["RHINO_MCP_CAPSULE_DIR"])
    manifest = {
        "capsule_id": capsule_id,
        "capability": capability,
        "definition_file": f"{capsule_id}.ghx",
        "audited": audited,
        "inputs": [{"name": "RHINOBEYOND_IN_LENGTH", "type": "number", "units": "mm", "required": True}],
        "outputs": [{"name": "RHINOBEYOND_OUT_LENGTH", "type": "number", "units": "mm"}],
    }
    path = directory / f"{capsule_id}.capsule.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest, path


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert result.content == []
    return result.structured_content


def test_capsule_reader_accepts_original_and_current_port_names():
    from rhinobeyond.grasshopper.ghx_parser import validate_capsule_manifest

    for family in ("ALMOND", "RHINOBEYOND"):
        manifest = dict(capsule_id="beam", capability="analyze", definition_file="beam.ghx",
                        audited=True, inputs=[dict(name=family + "_IN_LENGTH", type="number")],
                        outputs=[dict(name=family + "_OUT_LENGTH", type="number")])
        assert validate_capsule_manifest(manifest) == []
        manifest["inputs"][0]["name"] = family + "_OUT_LENGTH"
        assert validate_capsule_manifest(manifest)


def test_lookup_parses_ghx_and_filters_capsules(tmp_path):
    params = stdio_parameters("standalone", tmp_path)
    library = Path(params.env["RHINO_MCP_LIBRARY_DIR"])
    (library / "frame.gh").write_bytes(zlib.compress(b"Zombie"))
    (library / "frame.ghx").write_bytes(zlib.compress(b"BeamView\x00Maximum displacement in metres"))
    (library / "frame.json").write_text('{"title": "Portal frame"}', encoding="utf-8")
    manifest, _ = make_capsule(params, "frame", capability="analyze")
    make_capsule(params, "unaudited", capability="analyze", audited=False)
    make_capsule(params, "other")

    async def check():
        async with open_stdio(params) as (client, _):
            listing = await call(client, "grasshopper_03-list_library")
            assert listing == {"logic_names": ["frame"], "total_entries": 1}
            logic = await call(client, "grasshopper_01-get_logic", logic_id="FRAME")
            assert logic["components"] == [{"name": "BeamView", "category": "karamba", "descriptions": []}]
            assert logic["all_descriptions"] == ["Maximum displacement in metres"]
            assert logic["metadata"]["title"] == "Portal frame"
            assert logic["metadata"]["capsule"] == manifest
            filtered = await call(client, "grasshopper_02-list_capsules", capability="ANALYZE",
                                  audited_only=True, field_groups=["ports"])
            assert filtered["total"] == 1
            capsule, = filtered["capsules"]
            assert capsule["capsule_id"] == "frame" and capsule["audited"] is True
            assert capsule["input_ports"] == manifest["inputs"]
            assert capsule["output_ports"] == manifest["outputs"]
            denied = await call(client, "grasshopper_04-run_definition", capsule_id="frame", inputs={})
            assert denied["error_code"] == "document_connection_required"
            assert denied["mutation_state"] == "none"

    asyncio.run(check())


def test_bound_execution_validates_inputs_and_preserves_evidence(tmp_path):
    params = stdio_parameters("terminal", tmp_path)
    _, manifest = make_capsule(params, "stair")
    make_capsule(params, "draft", audited=False)
    log = tmp_path / "fixture-capsule-calls.jsonl"

    async def check():
        async with open_stdio(params) as (client, _):
            async def run(capsule_id, inputs, **options):
                return await call(client, "grasshopper_04-run_definition", capsule_id=capsule_id,
                                  inputs=inputs, **options)

            unknown = await run("absent", {})
            assert unknown["status"] == "error" and "stair" in unknown["available_capsules"]
            unaudited = await run("draft", {})
            assert unaudited["status"] == "error" and "not audited" in unaudited["message"]
            missing = await run("stair", {})
            assert missing["status"] == "error" and missing["valid_inputs"] == ["RHINOBEYOND_IN_LENGTH"]
            invalid = await run("stair", {"RHINOBEYOND_IN_LENGTH": True})
            assert invalid["status"] == "error" and "finite number" in invalid["message"]
            assert not log.exists()

            completed = await run("stair", {"RHINOBEYOND_IN_LENGTH": 180}, seed=7, timeout_s=10)
            assert completed["status"] == "ok" and completed["mutation_state"] == "completed"
            assert completed["outputs"] == {"RHINOBEYOND_OUT_LENGTH": 180}
            assert completed["baked_guids"] == [BAKED_CURVE]
            assert completed["confidence"] == "medium"
            request, = log.read_text(encoding="utf-8").splitlines()
            native = json.loads(request)
            assert Path(native["manifest_path"]) == manifest
            assert native["inputs"] == {"RHINOBEYOND_IN_LENGTH": 180}
            assert native["seed"] == 7 and native["timeout_s"] == 10

            partial = await run("stair", {"RHINOBEYOND_IN_LENGTH": 120})
            assert partial["status"] == "error" and partial["mutation_state"] == "unknown"
            assert partial["requires_reconciliation"] is True
            assert partial["baked_guids"] == [BAKED_CURVE]
            assert partial["warnings"] == ["Undo did not restore the prior document."]

    asyncio.run(check())
