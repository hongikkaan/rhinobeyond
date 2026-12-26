"""Exercise the portable CLI without a Rhino process."""
import asyncio
import json
import os
import subprocess
import sys

from render_tool_declarations import ROOT, isolated_environment, open_stdio, stdio_parameters


def block_network(tmp_path, env):
    # Record attempted connections even when the application catches the error.
    probe = tmp_path / "network.log"
    (tmp_path / "sitecustomize.py").write_text(
        "import socket, sys\nfrom pathlib import Path\n"
        # Windows asyncio wakes its own event loop with socket.socketpair().
        "self_pipe = getattr(socket.socketpair, '__code__', None)\n"
        "def audit(event, args):\n"
                "    if event == 'socket.connect' and sys._getframe(1).f_code is not self_pipe:\n"
        f"        Path({str(probe)!r}).touch()\n"
        "        raise OSError('network disabled')\n"
        "sys.addaudithook(audit)\n"
    )
    env["PYTHONPATH"] = str(tmp_path) + os.pathsep + env["PYTHONPATH"]
    return probe


def test_doctor_checks_local_environment(tmp_path):
    env = isolated_environment(tmp_path)
    probe = block_network(tmp_path, env)
    libraries = ["DRAWING", "DIAGRAM", "GENERATED"]
    for name in libraries:
        (tmp_path / f"RHINO_MCP_{name}_ASSET_DIR" / "manifest.json").write_text('{"assets": []}')

    def doctor():
        return subprocess.run([sys.executable, "-m", "rhinobeyond", "doctor"], env=env,
                              cwd=ROOT, capture_output=True, text=True, timeout=45)

    healthy = doctor()
    assert healthy.returncode == 0 and "All checks passed." in healthy.stdout, healthy.stdout
    (tmp_path / "RHINO_MCP_DRAWING_ASSET_DIR" / "manifest.json").unlink()
    broken = doctor()
    assert broken.returncode == 1 and "manifest.json missing" in broken.stdout
    (tmp_path / "RHINO_MCP_DRAWING_ASSET_DIR" / "manifest.json").write_text('{"assets": null}')
    invalid = doctor()
    assert invalid.returncode == 1 and "manifest.json invalid" in invalid.stdout
    duplicate = {"asset_id": "same", "file": "same.3dm"}
    manifest = tmp_path / "RHINO_MCP_DRAWING_ASSET_DIR" / "manifest.json"
    manifest.write_text(json.dumps({"assets": [duplicate, duplicate]}))
    assert doctor().returncode == 1
    manifest.write_text("{}", encoding="utf-8-sig")
    assert doctor().returncode == 0
    assert not probe.exists()


def test_default_server_requires_document(tmp_path, standalone_tool_names):
    params = stdio_parameters("standalone", tmp_path)
    # An inherited path alone cannot authorize a request to this model.
    probe = block_network(tmp_path, params.env)
    params.env["RHINOBEYOND_MODEL_PATH"] = str(tmp_path / "private.3dm")
    params.env["RHINOBEYOND_PROJECT_ROOT"] = str(tmp_path)
    (tmp_path / "source.3dm").write_bytes(b"fixture")
    library = tmp_path / "RHINO_MCP_DRAWING_ASSET_DIR"

    async def check():
        async with open_stdio(params) as (client, _):
            listed = (await client.list_tools()).tools
            assert len(listed) == len(standalone_tool_names)
            assert {tool.name for tool in listed} == standalone_tool_names
            assert f"공용 도구 {len(listed)}개" in (ROOT / "src/mcp/SPEC.md").read_text(encoding="utf-8")
            assert len((await client.list_resources()).resources) == 1
            assert len((await client.list_resource_templates()).resource_templates) == 6
            catalogue = await client.read_resource("rhinobeyond://assets/catalogue")
            assert json.loads(catalogue.contents[0].text)["library_id"] == "model_assets"
            local = await client.call_tool("scene_07-list", {})
            assert local.structured_content["scenes"] == []
            missing = await client.call_tool("asset_02-place", {"asset_id": "absent", "space": "ModelSpace"})
            assert missing.structured_content["error_code"] == "asset_not_found"
            missing_diagram = await client.call_tool("diagram_03-place", {"asset_id": "absent", "space": "ModelSpace"})
            assert "Unknown diagram asset_id" in missing_diagram.structured_content["message"]
            before = set(library.rglob("*"))
            for name, args in [
                ("inspect_03-get_document_context", {}),
                ("asset_04-register", {"asset_id": "fixture", "name": "Fixture", "category": "Fixture",
                                       "source_3dm": "source.3dm"}),
                ("script_02-run_rhino", {"script": "print(1)"}),
                ("scene_05-get_holon", {"holon_id": "fixture", "live": True}),
            ]:
                rejected = await client.call_tool(name, args)
                body = rejected.structured_content

                assert rejected.is_error and body["error_code"] == "document_connection_required", body
                if name == "script_02-run_rhino":
                    assert body["mutation_state"] == "not_started"
                assert "RhinoTerminal" in body["message"] and "connect_01-list_up" in body["message"]
            assert set(library.rglob("*")) == before

    asyncio.run(check())
    assert not probe.exists()


def test_workspace_tools_require_document_connection(tmp_path):
    params = stdio_parameters("standalone", tmp_path)
    params.env["RHINOBEYOND_MODEL_PATH"] = str(tmp_path / "inherited.3dm")

    async def call(client, name, *, legacy=False, **request):
        args = {"request": request} if legacy else request
        result = await client.call_tool(name, args)
        return result.structured_content

    async def check():
        async with open_stdio(params) as (client, _):
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert "plan_03-set_working" not in names and "plan_09-rename_artifact_folder" not in names
            plan = (await call(client, "plan_02-create", target="plan", title="Study", goal="Review"))["plan"]
            updated = await call(client, "plan_12-update", target="plan", plan_id=plan["plan_id"], takeaways="saved")
            assert updated["changed"] is True
            before = await call(client, "plan_05-get", target="plan", plan_id=plan["plan_id"], include_details=True)
            assert before["plan"]["takeaways"] == "saved"
            legacy_get = await call(client, "plan_05-get", legacy=True, target="plan", plan_id=plan["plan_id"], include_details=True)
            assert legacy_get == before

        async with open_stdio(params) as (reopened, _):
            assert await call(reopened, "plan_05-get", target="plan", plan_id=plan["plan_id"], include_details=True) == before

    asyncio.run(check())


def test_egress_only_observes_valid_object_ids(tmp_path):
    params = stdio_parameters("standalone", tmp_path)
    params.env["RHINO_MCP_CONSTRUCTION_DIR"] = str(ROOT / "src/mcp/profiles/construction_system")
    exit_ = {"x_mm": 0, "y_mm": 0, "width_mm": 900}

    async def check():
        async with open_stdio(params) as (client, _):
            async def review(**fields):
                result = await client.call_tool("analysis_05-check_egress", {
                    "exits": [{**exit_, **fields}], "plate_bounds_mm": [0, 0, 10000, 10000],
                })
                return result.structured_content

            assert (await review())["checks"]
            invalid = await review(object_id="not-a-guid")
            assert invalid["invalid_exits"][0]["reason_code"] == "invalid_object_id"
            live = await review(object_id="53cebe36-0080-45de-bdb3-1fae50e88001")
            assert live.get("error_code") == "document_connection_required", live

    asyncio.run(check())
