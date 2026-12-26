"""Build the distribution and start its installed console entry point."""
import asyncio
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from jsonschema import Draft202012Validator
from mcp.client.stdio import StdioServerParameters
import pytest

from render_tool_declarations import ROOT, isolated_environment, open_stdio, stdio_parameters
from test_asset_recovery import COMMUNITY_ENVS, GENERATED_ENV, NO_NETWORK

# Resolve the actual installed distribution's exported console entry point.
_ENTRY_POINT = """
from importlib.metadata import distributions
from pathlib import Path
import sys

installed = Path(sys.argv.pop(1))
sys.path.insert(0, str(installed))
from rhinobeyond import __file__ as package
assert Path(package).is_relative_to(installed)
distribution, = distributions(path=[str(installed)])
entry, = (entry for entry in distribution.entry_points if entry.group == "console_scripts")
assert (entry.name, entry.value) == ("rhinobeyond", "rhinobeyond.cli:main")
raise SystemExit(entry.load()())
"""


@pytest.fixture(scope="module")
def wheel_install(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("rhinobeyond-wheel")
    env = isolated_environment(tmp_path / "state")
    env.update(TEMP=str(tmp_path), TMP=str(tmp_path), TMPDIR=str(tmp_path))
    env.pop("PYTHONPATH")
    distributions = tmp_path / "dist"
    subprocess.run(["uv", "build", "--offline", "--out-dir", str(distributions)],
                   cwd=ROOT, env=env, check=True, timeout=120)
    wheel, = distributions.glob("*.whl")
    installed = tmp_path / "installed"
    subprocess.run(["uv", "pip", "install", "--offline", "--no-deps", "--target", str(installed), str(wheel)],
                   cwd=tmp_path, env=env, check=True, timeout=60)
    return installed


def test_installed_wheel_policy(tmp_path, wheel_install, standalone_tool_names):
    env = isolated_environment(tmp_path / "state")
    env.pop("PYTHONPATH")
    local_data = str(tmp_path / "local-data")
    env.update(LOCALAPPDATA=local_data, XDG_DATA_HOME=local_data)
    for key in ("RHINO_MCP_CONSTRUCTION_DIR", "RHINO_MCP_HISTORY_DIR", "RHINO_MCP_DRAFTING_DIR"):
        env.pop(key)
    installed = wheel_install
    package = installed / "rhinobeyond"
    # Manual PDF needs the adjacent RhinoCore launcher in an installed distribution.
    section = Path("drawing/PlanSection")
    for name in ("PlanSection.py", "PlanSectionPDF.py", "PlanSectionPDF.ps1", "run_rhino_core.ps1"):
        assert (package / section / name).read_bytes() == (ROOT / "src/mcp" / section / name).read_bytes()
    contract = "public_contract_data.json"
    assert json.loads((package / contract).read_text(encoding="utf-8")) == json.loads(
        (ROOT / "src/mcp" / contract).read_text(encoding="utf-8")
    )
    # The installed feature must include the same Rhino sources and tool contracts as the checkout.
    for feature in ("inspect", "capture"):
        source = ROOT / "src/mcp" / feature
        for artifact in [source / "SPEC.md", *source.glob("native/*.cs")]:
            shipped = package / feature / artifact.relative_to(source)
            assert shipped.read_text(encoding="utf-8") == artifact.read_text(encoding="utf-8")

    assert not (package / "context/guides").exists()
    assert not (package / "script/rhino3d-scripts").exists()
    metadata = package / "metadata_library.json"
    policy_files = {
        "metadata": [metadata],
        "about-rhino": [package / "context/about-rhino.md"],
        "rhinocode": [package / "script/RHINOCODE-INSTRUCTIONS.md"],
    }

    params = StdioServerParameters(command=sys.executable, args=["-I", "-B", "-X", "utf8", "-c", _ENTRY_POINT,
                                                                str(installed), "serve"], cwd=tmp_path, env=env)

    # Startup and the basic guide work without the advisory document.
    metadata_bytes = metadata.read_bytes()
    metadata.unlink()

    async def inspect():
        async with open_stdio(params) as (client, initialized):
            assert initialized.instructions is None
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert tools.keys() == standalone_tool_names
            assert len((await client.list_resources()).resources) == 1
            assert len((await client.list_resource_templates()).resource_templates) == 6
            catalogue = await client.read_resource("rhinobeyond://assets/catalogue")
            assert json.loads(catalogue.contents[0].text)["library_id"] == "model_assets"
            rejected = await client.call_tool("inspect_03-get_document_context", {})
            assert rejected.is_error
            assert rejected.structured_content["error_code"] == "document_connection_required"
            assert {"script_01-run_project_python", "script_03-get_execution"}.isdisjoint(tools)
            for tool, args, evidence in (
                ("script_02-run_rhino", {"script": "result = 1"}, {"mutation_state": "not_started"}),
                ("script_04-save_document", {}, {"saved": False}),
            ):
                response = await client.call_tool(tool, args)
                error = response.structured_content
                assert response.is_error and error["error_code"] == "document_connection_required"
                assert evidence.items() <= error.items()
            name = "context_01-get_policy"
            validator = Draft202012Validator(tools[name].output_schema)
            result = await client.call_tool(name, {})
            assert not result.is_error, result.content
            guide = result.structured_content
            validator.validate(guide)
            assert guide["selected_policy"] == "basic"
            assert set(guide["tools"]) == tools.keys()
            assert {"context_04-get_project_info", "context_05-upsert_project_file", "context_06-attach_references"}.isdisjoint(tools)

            result = await client.call_tool("research_02-get_typology_narrative", {
                "query": "Catal Huyuk", "field_groups": ["narrative", "source"],
            })
            assert not result.is_error, result.content
            narrative = result.structured_content
            entry, = narrative["entries"]
            assert entry["typology_id"] == "dense-roof-access-settlement"
            assert "Catal Huyuk" in entry["narrative"]
            assert entry["precedents"][0]["name"] == "Catal Huyuk"
            assert "project-specific dimensions" in narrative["source"]

            result = await client.call_tool("research_03-search_details", {
                "query": "접합", "field_groups": ["source"],
            })
            assert not result.is_error, result.content
            details = result.structured_content
            assert any(source["source_id"] == "dataholz" and "junction" in source["matched_terms"]
                       for source in details["sources"])
            assert "source directories" in details["scope"]

            metadata.write_bytes(metadata_bytes)
            restored_reply = await client.call_tool(name, {})
            assert not restored_reply.is_error, restored_reply.content
            restored_basic = restored_reply.structured_content
            assert restored_basic["guide_version"] != guide["guide_version"]
            for policy, files in policy_files.items():
                result = await client.call_tool(name, {"policy": policy})
                assert not result.is_error, result.content
                value = result.structured_content
                validator.validate(value)
                assert value["selected_policy"] == policy
                assert value["guide_version"] == restored_basic["guide_version"]
                expected = {f"src/mcp/{path.relative_to(package).as_posix()}": path.read_text(encoding="utf-8-sig")
                            for path in files}
                assert {ref["path"]: ref["sha256"] for ref in value["source_refs"]} == {
                    path: sha256(content.encode("utf-8")).hexdigest() for path, content in expected.items()
                }
                if policy == "metadata":
                    assert value["policy"] == json.loads(next(iter(expected.values())))
                else:
                    assert value["text"] == next(iter(expected.values())).strip()
                    assert value["text"]

            batch_reply = await client.call_tool(name, {"policies": ["about-rhino", "rhinocode"]})
            assert not batch_reply.is_error, batch_reply.content
            batch = batch_reply.structured_content
            validator.validate(batch)
            assert batch["selected_policies"] == ["about-rhino", "rhinocode"]
            assert batch["guide_version"] == restored_basic["guide_version"]
            assert set(batch["policies"]) == {"about-rhino", "rhinocode"}
            for args in (
                {"policy": "basic", "policies": ["about-rhino"]},
                {"policy": "rhino_scripting"},
                {"fundamental": "drawing-meaning"},
                {"framework": "about-rhino"},
                {"workflow": "drawing"},
            ):
                rejected = await client.call_tool(name, args)
                assert rejected.is_error and rejected.structured_content["error_code"] == "invalid_arguments"

    asyncio.run(inspect())


def test_installed_model_imports(tmp_path, wheel_install):
    script = """
from pathlib import Path
import sys

installed = Path(sys.argv[1])
sys.path.insert(0, str(installed))
from rhinobeyond.model import modeling_policy, modeling_setup
from rhinobeyond.features.modeling.modeling_policy import material_layer
from rhinobeyond.features.modeling.modeling_setup import material_script

assert Path(modeling_policy.__file__).is_relative_to(installed)
assert material_layer is modeling_policy.material_layer
assert material_script is modeling_setup.material_script
assert material_layer({"category": "wood", "material_id": "oak"})["path"] == "M::wood::oak"
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script, str(wheel_install)],
                   cwd=tmp_path, check=True, timeout=30)


def test_installed_asset_authoring(tmp_path, wheel_install):
    # A packaged Python client can inspect assets with the published imports and preparation scripts.
    entry = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from rhinobeyond.asset import preparation
from hashlib import sha256
from rhinobeyond.features.assets.drafting import file_sha
from rhinobeyond.features.assets.drawing_assets import register_prepared_3dm
from rhinobeyond.features.exchange.exchange import contract_paths
assert contract_paths(Path.cwd(), "chair") == (Path.cwd() / "chair.glb", Path.cwd() / "chair.rhinobeyond.json")
assert callable(register_prepared_3dm)
assert preparation.TEMPLATES.is_relative_to(Path(sys.argv[1]))
for name in ("merge.py.txt", "headless.cs.txt"):
    template = preparation.TEMPLATES / name
    data = template.read_bytes()
    assert data and file_sha(template) == sha256(data).hexdigest().upper()
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", entry, str(wheel_install)],
                   cwd=tmp_path, check=True, timeout=45)


def test_installed_wheel_grasshopper_parser(tmp_path, wheel_install):
    assert not (wheel_install / "rhinobeyond/grasshopper/authoring").exists()
    env = isolated_environment(tmp_path / "state")
    env.pop("PYTHONPATH")
    fixture = tmp_path / "beam.ghx"
    fixture.write_text("<Archive>BeamView</Archive>", encoding="utf-8")
    entry = (
        "import runpy, sys; from pathlib import Path; "
        "installed = Path(sys.argv.pop(1)); sys.path.insert(0, str(installed)); "
        "from rhinobeyond import __file__ as package; assert Path(package).is_relative_to(installed); "
        "from rhinobeyond.grasshopper.ghx_parser import GHParser; "
        "from rhinobeyond.features.grasshopper.ghx_parser import GHParser as legacy; "
        "assert legacy is GHParser; parser = sys.argv.pop(1); runpy.run_module(parser, run_name='__main__')"
    )
    for parser in ("rhinobeyond.grasshopper.ghx_parser", "rhinobeyond.features.grasshopper.ghx_parser"):
        result = subprocess.run([sys.executable, "-I", "-B", "-c", entry, str(wheel_install), parser, str(fixture)],
                                cwd=tmp_path, env=env, capture_output=True, text=True, check=True, timeout=45)
        context = json.loads(result.stdout)
        assert context["file_name"] == "beam.ghx"
        assert any(component["category"] == "karamba" for component in context["components"])


@pytest.mark.parametrize("route", ["wheel", "terminal"])
def test_asset_resources_from_search(tmp_path, wheel_install, route):
    # Follow real catalogue handles using the shipped drawings, models and previews.
    if route == "wheel":
        package = wheel_install / "rhinobeyond"
        params = StdioServerParameters(command=sys.executable, args=[
            "-I", "-B", "-X", "utf8", "-c", _ENTRY_POINT, str(wheel_install), "serve",
        ], cwd=tmp_path, env=isolated_environment(tmp_path / "state"))
        params.env.pop("PYTHONPATH")
        generated = package / "data/GeneratedAssetfiles"
        drafting = package / "data/Draftingfiles"
    else:
        params = stdio_parameters(route, tmp_path)
        generated = ROOT / "asset/models/GeneratedAssetfiles"
        drafting = ROOT / "asset/drawing/Draftingfiles"
    params.env.update(RHINO_MCP_GENERATED_ASSET_DIR=str(generated), RHINO_MCP_DRAFTING_DIR=str(drafting))

    async def inspect():
        async with open_stdio(params) as (client, _):
            assets = "rhinobeyond://assets"
            asset_id = "gen-park-bench-1"
            uri = f"{assets}/{asset_id}"
            template = assets + "/{asset_id}"
            drawing_template = "/{asset_id}/drawing/{view}/{scale}"
            resources = (await client.list_resources()).resources
            assert [str(resource.uri) for resource in resources] == [assets + "/catalogue"]
            templates = (await client.list_resource_templates()).resource_templates
            assert {resource.uri_template for resource in templates} == {
                template + suffix for suffix in ("/passport", "/preview", "/sources")
            } | {assets + drawing_template, "rhinobeyond://drawing" + drawing_template, "rhinobeyond://repository/{asset_id}"}

            async def tool(tool_name, **values):
                result = await client.call_tool(tool_name, values)
                assert not result.is_error, result.content
                return result.structured_content

            async def resource_text(location):
                result = await client.read_resource(location)
                return result.contents[0].text

            listing = await tool("asset_00-search_list", query=asset_id)
            item, = listing["assets"]
            detail = (await tool("asset_01-get", name=item["name"]))["asset"]
            assert detail["asset_id"] == asset_id and detail["model_status"] == "needs_conversion"
            assert detail["2d_ready"] and not detail["3d_ready"]
            catalogue = json.loads(await resource_text(assets + "/catalogue"))
            entry = next(row for row in catalogue["assets"] if row["asset_id"] == asset_id)
            record = json.loads(await resource_text(entry["record_uri"]))
            source = json.loads(await resource_text(uri + "/sources"))["record"]
            source_path = Path(record["local_files"][record["source_file"]])
            assert source_path == generated / source["model_file"]
            assert sha256(source_path.read_bytes()).hexdigest().upper() == source["model_sha256"]
            assert record["provenance"] == source

            passport = json.loads(await resource_text(uri + "/passport"))
            assert passport["passport"]["asset_id"] == asset_id and passport["file_available"]
            preview = await client.read_resource(passport["preview_uri"])
            assert b64decode(preview.contents[0].blob) == (generated / "previews" / f"{asset_id}.png").read_bytes()
            package = await tool("asset_00-search_list", asset_id=asset_id)
            svg = await resource_text(package["plan_svg_uri"])
            # Both advertised templates serve the same verified bundled representation.
            assert await resource_text(f"rhinobeyond://drawing/{asset_id}/drawing/plan/50") == svg
            view = next(view for view in record["drawing"]["views"] if view["view"] == "plan" and view["scale"] == 50)
            assert svg.encode() == Path(record["local_files"][view["svg"]]).read_bytes()

    asyncio.run(inspect())


def test_installed_structure_api_and_cli(tmp_path, wheel_install):
    env = isolated_environment(tmp_path / "state")
    env.pop("PYTHONPATH")
    # Profiles cross the package boundary when the panel starts a clean solver process.
    cli = [sys.executable, "-I", "-B", "-X", "utf8", "-c", _ENTRY_POINT, str(wheel_install), "solve"]
    result = subprocess.run(cli, input='{"ping": true}', text=True, capture_output=True,
                            env=env, cwd=tmp_path, timeout=30, check=True)
    listing = json.loads(result.stdout)["design_codes"]
    profile = next(item for item in listing["profiles"] if item["id"] == listing["default"])
    assert profile["id"] == "eurocode" and profile["deflection_limit_ratio"] == 250

    # Existing direct imports must share class and module identities with the solver.
    check_imports = """
from importlib import import_module
from pathlib import Path
import sys

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
for module in ("native_structure", "frame_solver", "ec3", "floor_loads", "asset_loads", "design_codes", "structure_study"):
    old = import_module(f"rhinobeyond.features.structure.{module}")
    assert old is import_module(f"rhinobeyond.analysis.{module}")
    assert Path(old.__file__).is_relative_to(root)
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", check_imports, str(wheel_install)],
                   env=env, cwd=tmp_path, timeout=30, check=True)


def test_installed_wheel_fetch_assets(tmp_path, wheel_install):
    env = isolated_environment(tmp_path / "state")
    env.pop("PYTHONPATH")
    env.pop(GENERATED_ENV)
    local_data = tmp_path / "local"
    env.update(LOCALAPPDATA=str(local_data), XDG_DATA_HOME=str(local_data))
    for key in COMMUNITY_ENVS:
        (Path(env[key]) / "manifest.json").write_text('{"assets": []}', encoding="utf8")

    package = wheel_install / "rhinobeyond"
    source = package / "data/GeneratedAssetfiles"
    version, = (p.name.removeprefix("rhinobeyond-").removesuffix(".dist-info")
                for p in wheel_install.glob("rhinobeyond-*.dist-info"))
    dest = local_data / "RhinoBeyond/GeneratedAssetfiles/releases" / version
    if sys.platform == "darwin":
        dest = tmp_path / "generated"
        env[GENERATED_ENV] = str(dest)
        dest.mkdir()
        (dest / "manifest.json").write_bytes((source / "manifest.json").read_bytes())

    def fetch(*args):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", NO_NETWORK + _ENTRY_POINT,
             str(wheel_install), "fetch-assets", *args],
            cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
        )

    manifest = (source / "manifest.json").read_bytes()
    assets = json.loads(manifest)["assets"]
    assert len(assets) == 50

    # A first-run report reads the manifest without populating the library.
    report = fetch("--report-only")
    assert report.returncode == 1, report.stdout + report.stderr
    assert "50 asset(s) need attention" in report.stdout
    assert not (dest / "models").exists()
    assert not local_data.exists()

    result = fetch()
    assert result.returncode == 0, result.stdout + result.stderr
    assert sum(line.startswith("  restored ") for line in result.stdout.splitlines()) == 50
    assert (dest / "manifest.json").read_bytes() == manifest
    for asset in assets:
        for key, field in (("file", "sha256"), ("contract_file", "contract_sha256")):
            assert sha256((source / asset[key]).read_bytes()).hexdigest().upper() == asset[field]
            assert sha256((dest / asset[key]).read_bytes()).hexdigest().upper() == asset[field]

    # A corrupt second source must leave both old destinations in place.
    model = dest / assets[0]["file"]
    sidecar = dest / assets[0]["contract_file"]
    model.write_bytes(b"old model")
    sidecar.write_bytes(b"old sidecar")
    user_file = dest / "user-notes.txt"
    user_file.write_bytes(b"keep user bytes")
    bundled_sidecar = source / assets[0]["contract_file"]
    valid_sidecar = bundled_sidecar.read_bytes()
    bundled_sidecar.write_bytes(b"damaged wheel sidecar")
    try:
        result = fetch()
        assert result.returncode == 1, result.stdout + result.stderr
        assert "bundled SHA-256 mismatch" in result.stdout
        assert model.read_bytes() == b"old model"
        assert sidecar.read_bytes() == b"old sidecar"

        env[GENERATED_ENV] = str(source)
        same_path = fetch()
        assert same_path.returncode == 1, same_path.stdout + same_path.stderr
        assert "destination is the bundle itself" in same_path.stdout
        assert bundled_sidecar.read_bytes() == b"damaged wheel sidecar"
    finally:
        bundled_sidecar.write_bytes(valid_sidecar)
    assert (dest / "manifest.json").read_bytes() == manifest
    assert user_file.read_bytes() == b"keep user bytes"
