"""Check the catalogs and startup guide a remote client actually receives."""
import asyncio
from copy import deepcopy
from hashlib import sha256
import json

from jsonschema import Draft202012Validator
import pytest

from bound_server_fixture import ASSET_INSTANCE
from render_tool_declarations import (
    CATALOG_SNAPSHOT, ROOT, SCHEMA_BASELINE, open_stdio, render_catalogs, schema_baseline, stdio_parameters,
)


CONNECT_TOOLS = {
    "connect_01-list_up", "connect_02-session", "connect_03-start_session",
    "connect_04-disconnect", "connect_05-close_session",
}
UNROUTED_TOOLS = {"context_01-get_policy", "connect_01-list_up", "connect_02-session", "connect_03-start_session"}
POLICY_TOOL = "context_01-get_policy"
CONNECTION_ID = "a" * 32
MODE_FIELDS = {
    "capture_02-inspection": ("display_mode",),
    "capture_03-current_view": ("display_mode",),
    "capture_04-defined_view": ("display_mode",),
}


def compare_inputs(name, terminal, beyond):
    expected, actual = deepcopy(terminal), deepcopy(beyond)
    if name not in UNROUTED_TOOLS:
        del actual["properties"]["connection_id"]
        actual["required"].remove("connection_id")
        if not actual["required"] and "required" not in expected:
            del actual["required"]

    # Hosts can supply examples for the same display mode inputs.
    for field in MODE_FIELDS.get(name, ()):
        for schema in (expected, actual):
            properties = schema["properties"]
            if name == "capture_02-inspection":
                properties = properties["views"]["items"]["properties"]
            properties[field].pop("examples", None)
    assert actual == expected, name


def check_inspect_and_view_inputs(tools, route):
    connection = {"connection_id": CONNECTION_ID} if route == "beyond" else {}
    for name, valid, invalid in (
        ("inspect_02-get_objects",
         ({"fields": ["id", "user_text"]},),
         ({"fields": ["unknown_field"]},)),
        ("asset_00-search_list",
         ({"query": "stair", "max_width_mm": 600.5}, {"asset_id": "door"}),
         ({"asset_id": "door", "max_width_mm": 600.5}, {"max_width_mm": "600"})),
        ("view_01-manipulate",
         ({"operation": "rotate", "mode": "orbit", "yaw_deg": 12.5}, {"operation": "zoom", "factor": 0.5}),
         ({"operation": "rotate", "yaw_deg": 12.5}, {"operation": "rotate", "mode": "orbit", "factor": 1},
          {"operation": "rotate", "mode": "orbit", "yaw_deg": "12.5"},
          {"operation": "zoom", "factor": 0.5, "pitch_deg": 12.5}, {"operation": "zoom", "factor": "0.5"})),
    ):
        schema = tools[name]["inputSchema"]
        if name in {"asset_00-search_list", "view_01-manipulate"}:
            # Codex needs the shared fields on one root object.
            assert schema["type"] == "object" and "anyOf" not in schema, name
        validator = Draft202012Validator(schema)
        for arguments in valid:
            validator.validate(connection | arguments)
        for arguments in invalid:
            assert not validator.is_valid(connection | arguments), (name, arguments)

    assert "BlockEditNew" in tools["intersect_01-find"]["description"]


async def inspect_route(route, directory):
    async with open_stdio(stdio_parameters(route, directory)) as (client, initialized):
        tools = {tool.name: tool.model_dump(mode="json", by_alias=True, exclude_none=True)
                 for tool in (await client.list_tools()).tools}
        guide = await client.call_tool(POLICY_TOOL, {})
        assert not guide.is_error, guide.content
        policy = guide.structured_content
        Draft202012Validator(tools[POLICY_TOOL]["outputSchema"]).validate(policy)
        assert policy["selected_policy"] == "basic"
        assert initialized.instructions
        assert POLICY_TOOL in initialized.instructions and 'policy="basic"' in initialized.instructions
        assert "tools/list" not in initialized.instructions and "fundamental" not in initialized.instructions
        assert f"guide_version={policy['guide_version']}" in initialized.instructions
        for key, source in (
            ("about-rhino", "src/mcp/context/about-rhino.md"),
            ("rhinocode", "src/mcp/script/RHINOCODE-INSTRUCTIONS.md"),
        ):
            reply = await client.call_tool(POLICY_TOOL, {"policy": key})
            assert not reply.is_error, reply.content
            assert reply.content == []
            value = reply.structured_content
            Draft202012Validator(tools[POLICY_TOOL]["outputSchema"]).validate(value)
            assert value["selected_policy"] == key
            assert value["guide_version"] == policy["guide_version"]
            text = (ROOT / source).read_text(encoding="utf-8-sig")
            assert value["text"] == text.strip()
            assert value["source_refs"] == [{"path": source, "sha256": sha256(text.encode("utf-8")).hexdigest()}]

        batch_reply = await client.call_tool(POLICY_TOOL, {"policies": ["basic", "about-rhino"]})
        assert not batch_reply.is_error, batch_reply.content
        assert batch_reply.content == []
        batch = batch_reply.structured_content
        Draft202012Validator(tools[POLICY_TOOL]["outputSchema"]).validate(batch)
        assert batch["guide_version"] == policy["guide_version"]
        assert batch["selected_policies"] == ["basic", "about-rhino"]
        assert set(batch["policies"]) == {"basic", "about-rhino"}
        assert set(batch["policies"]["basic"]["tools"]) == set(tools)
        assert set(batch["policies"]["basic"]["tools_summary"]) == set(tools)
        assert "guide_version" not in batch["policies"]["basic"]

        conflict = await client.call_tool(POLICY_TOOL, {"policy": "basic", "policies": ["about-rhino"]})
        assert conflict.is_error and conflict.content == []
        assert conflict.structured_content["error_code"] == "invalid_arguments"

        assert set(policy["available_policies"]) == {"basic", "metadata", "about-rhino", "rhinocode", "script_preset"}
        assert set(policy["tools"]) == set(tools)
        assert set(policy["tools_summary"]) == set(tools)
        drawing = tools["drawing_06-generate_plan_section"]
        assert "첨부 참조 파일의 모델 형상을 포함하거나 제외" in drawing["description"]
        assert "생략하면 Create는 제외, Update는 기존 설정 유지" in json.dumps(drawing["inputSchema"], ensure_ascii=False)
        check_inspect_and_view_inputs(tools, route)
        if route == "beyond":
            assert initialized.server_info.name == "beyond"
            assert initialized.capabilities.resources is None
            listed = await client.call_tool("connect_01-list_up", {})
            assert not listed.is_error, listed.content
            assert listed.structured_content == {"targets": []}
            missing = await client.call_tool("context_04-get_project_info", {})
            assert missing.is_error
            assert missing.content == [] and "connection_id" in missing.structured_content["message"]
        else:
            for args in (
                {"target": "plan", "title": "Review", "goal": "Review the entrance", "scene_id": "obsolete"},
                {"request": {"target": "plan", "title": "Review", "goal": "Review the entrance", "scene_id": "obsolete"}},
            ):
                rejected = await client.call_tool("plan_02-create", args)
                assert rejected.is_error
                error = rejected.structured_content
                assert rejected.content == []
                assert error["status"] == "error" and error["error_code"] == "invalid_arguments"
            missing_rules = await client.call_tool("analysis_05-check_egress", {
                "plate_bounds_mm": [0, 0, 10000, 10000], "exits": [{"x_mm": 0, "y_mm": 0, "width_mm": 900}],
            })
            assert missing_rules.is_error
            assert missing_rules.structured_content == {
                "status": "error",
                "message": "egress_rules missing from the construction manifest.",
            }
        return tools, initialized.instructions


def test_metadata_policy(tmp_path):
    source = "src/mcp/metadata_library.json"
    raw = (ROOT / source).read_text(encoding="utf-8")

    async def read_metadata(route):
        async with open_stdio(stdio_parameters(route, tmp_path / route)) as (client, _):
            result = await client.call_tool(POLICY_TOOL, {"policy": "metadata"})
            assert not result.is_error, result.content
            content = result.structured_content
            assert result.content == []
            assert content["selected_policy"] == "metadata"
            assert content["policy"] == json.loads(raw)
            assert content["source_refs"] == [{"path": source, "sha256": sha256(raw.encode("utf-8")).hexdigest()}]
            return content

    assert asyncio.run(read_metadata("terminal")) == asyncio.run(read_metadata("beyond"))


@pytest.mark.parametrize("route", ("terminal", "beyond"))
def test_catalog_tools_reject_in_structured_json(tmp_path, route):
    async def run():
        async with open_stdio(stdio_parameters(route, tmp_path)) as (client, _):
            listed = (await client.list_tools()).tools
            names = {tool.name for tool in listed}
            expected = set(json.loads(SCHEMA_BASELINE.read_text(encoding="utf-8")))
            if route == "beyond":
                expected.update(CONNECT_TOOLS)
            assert len(listed) == len(names)
            assert names == expected
            # Never dispatch a valid call: reject at the schema or missing-connection gate.
            arguments = {"unexpected_response_audit_field": True}
            for tool in listed:
                assert not Draft202012Validator(tool.input_schema).is_valid(arguments), tool.name
                reply = await client.call_tool(tool.name, arguments)
                assert reply.is_error and not reply.content, (tool.name, reply)
                assert reply.structured_content["error_code"] == "invalid_arguments", (tool.name, reply)
                assert reply.structured_content["message"], tool.name

    asyncio.run(run())


def test_asset_category_suggestions_follow_the_library_without_restricting_inputs(tmp_path):
    def publish_manifest(path, *categories):
        path.write_text(json.dumps({"library_id": "drawing_assets", "assets": [
            {"asset_id": f"fixture-{index}", "file": f"fixture-{index}.3dm", "category": category}
            for index, category in enumerate(categories)
        ]}), encoding="utf-8")

    async def inspect(route):
        params = stdio_parameters(route, tmp_path / route)
        manifest = tmp_path / route / "RHINO_MCP_DRAWING_ASSET_DIR" / "manifest.json"
        publish_manifest(manifest, "Furniture")
        async with open_stdio(params) as (client, _):
            for categories in (["Furniture"], ["Furniture", "Site"]):
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                for name in ("asset_00-search_list", "asset_04-register"):
                    category = tools[name].input_schema["properties"]["category"]
                    assert category["examples"] == categories
                    assert Draft202012Validator(category).is_valid("New category")
                publish_manifest(manifest, "Furniture", "Site")
                if route == "beyond":
                    assert not (tmp_path / route / "direct.sqlite3").exists()

    asyncio.run(inspect("beyond"))
    asyncio.run(inspect("terminal"))


@pytest.mark.parametrize("route", ["terminal", "beyond_asset_fixture"])
def test_asset_structured_stdio_roundtrip(tmp_path, route, bound_stdio):
    project = tmp_path if route == "terminal" else tmp_path / "worker"
    project.mkdir(exist_ok=True)
    (project / "library-input.3dm").write_bytes(b"600")
    full_name = str(project / "Bench")

    async def check():
        async with bound_stdio() as (client, connection):
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}

            async def call(name, arguments, *, error=False):
                result = await client.call_tool(name, {**arguments, **connection})
                assert result.is_error == error, result.content
                data = result.structured_content
                assert result.content == []
                Draft202012Validator(tools[name].output_schema).validate(data)
                return data

            selection = {"asset_id": "bench"}
            registered = await call("asset_04-register", {
                **selection, "source_3dm": "library-input.3dm", "name": full_name, "category": "Street furniture",
            })
            assert set(registered) == {"status", "model_path", "package_dir"}
            assert registered["status"] == "executed"
            listed = await call("asset_00-search_list", {})
            assert listed["assets"] == [{"name": full_name, "category": "Street furniture", "volume_m3": 0.081}]
            details = await call("asset_01-get", {"name": f" {listed['assets'][0]['name']} "})
            assert details["asset"]["2d_ready"] and details["asset"]["3d_ready"]
            assert details["asset"]["volume_m3"] == 0.081
            package = await call("asset_00-search_list", selection)
            assert package["manifest"]["scales"] == [50] and "status" not in package
            invalid = await call("asset_00-search_list", {**selection, "query": ""}, error=True)
            assert set(invalid) == {"error_code", "message"}

            model_path = project / registered["model_path"]
            model_path.write_bytes(b"900")
            refreshed = await call("asset_03-refresh", selection)
            assert set(refreshed) == set(registered) and refreshed["model_path"] == registered["model_path"]
            assert refreshed["status"] == "executed" and refreshed["package_dir"] != registered["package_dir"]
            details = await call("asset_01-get", selection)
            assert details["asset"]["volume_m3"] == 0.1215

            guide = details["next_step_guide"]
            assert all(value in guide for value in ('asset_02-place tool', 'space="ModelSpace"', 'floor=""'))
            assert "PageSpace" not in guide and "layout_id" not in guide
            destination = {"asset_id": details["asset"]["asset_id"], "floor": "2F", "space": "ModelSpace"}
            placed = await call("asset_02-place", destination)
            assert placed["status"] == "executed" and placed["rhino_guid"] == ASSET_INSTANCE
            assert placed["space"] == "ModelSpace" and "layout_id" not in placed
            partial = await call("asset_02-place", {**destination, "x": -1}, error=True)
            assert partial["rhino_guid"] == ASSET_INSTANCE and partial["mutation_applied"] is None
            assert partial["requires_reconciliation"] and partial["mutation_state"] == "partial"

            admission_failure_marker = project / "fixture-admission-failure"
            admission_failure_marker.touch()
            rejected = await call("asset_02-place", destination, error=True)
            assert rejected["error_code"] == "asset_request_not_started"
            assert rejected["mutation_applied"] is False and rejected["mutation_state"] == "not_started"
            admission_failure_marker.unlink()

            index_failure_marker = project / "fixture-index-failure"
            index_failure_marker.touch()
            published = await call("asset_04-register", {
                "asset_id": "bench-copy", "source_3dm": "library-input.3dm", "name": "Bench copy", "category": "Site",
            }, error=True)
            assert published["error_code"] == "asset_index_refresh_failed"
            assert published["registration_applied"] is True and published["live_index_refreshed"] is False
            assert published["next_step_guide"]
            index_failure_marker.unlink()

            (project / "fixture-publication-uncertain").touch()
            model_path.write_bytes(b"1000")
            unconfirmed = await call("asset_03-refresh", selection, error=True)
            assert unconfirmed["error_code"] == "asset_publication_unconfirmed"
            assert unconfirmed["registration_applied"] is None and unconfirmed["requires_reconciliation"]
            assert unconfirmed["next_step_guide"]

    asyncio.run(check())


def test_beyond_lists_tools_during_project_connection(tmp_path):
    params = stdio_parameters("beyond_asset_fixture", tmp_path)
    params.args.append("--gate-describe")
    assert params.env is not None
    params.env["RHINO_MCP_DRAWING_ASSET_DIR"] = "library"

    def manifest(directory, library_id, category):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "manifest.json").write_text(json.dumps({
            "library_id": library_id, "assets": [{"category": category}],
        }), encoding="utf-8")

    manifest(tmp_path / "RHINO_MCP_GENERATED_ASSET_DIR", "generated_assets", "Shared")

    async def check():
        async with open_stdio(params) as (client, _):
            async def catalog(expected):
                # Listing must finish while describe is still held at the gate.
                async with asyncio.timeout(10):
                    tools = (await client.list_tools()).tools
                schemas = {tool.name: tool.model_dump(mode="json") for tool in tools}
                for name in ("asset_00-search_list", "asset_04-register"):
                    category = schemas[name]["input_schema"]["properties"]["category"]
                    assert category.pop("examples") == expected
                return schemas

            baseline = await catalog(["Shared"])
            for index in (1, 2):
                project = tmp_path / f"p{index}"
                host = f"fixture-{index}"
                connect = asyncio.create_task(client.call_tool("connect_02-session", {
                    "host_id": host, "model_path": str(project / f"{host}.3dm"),
                }))
                try:
                    async with asyncio.timeout(10):
                        while not (project / "describing").exists():
                            await asyncio.sleep(0.02)
                    assert not connect.done()
                    manifest(project / "library", "drawing_assets", f"Project {index}")
                    expected = ["Shared"] if index == 1 else ["Project 1", "Shared"]
                    assert await catalog(expected) == baseline
                finally:
                    (project / "resume").touch()
                    attached = await connect
                assert not attached.is_error, attached.content
                expected = ["Project 1", "Shared"] if index == 1 else ["Shared"]
                assert await catalog(expected) == baseline

    asyncio.run(check())


def test_construction_guidance_lookup_by_object_system_id(tmp_path):
    tool_name = "research_01-get_construction_guidance"
    system_id = "wood-joist-floor"
    manifest = json.loads((ROOT / "src/mcp/profiles/construction_system/manifest.json").read_text(encoding="utf-8"))
    system = next(item for item in manifest["systems"] if item["system_id"] == system_id)
    similar = {**system, "system_id": f"{system_id}-retrofit", "name": "Wood joist floor retrofit"}
    params = stdio_parameters("terminal", tmp_path)
    (tmp_path / "RHINO_MCP_CONSTRUCTION_DIR" / "manifest.json").write_text(
        json.dumps({**manifest, "systems": [similar, system]}), encoding="utf-8",
    )

    async def lookup():
        async with open_stdio(params) as (client, _):
            tool = next(tool for tool in (await client.list_tools()).tools if tool.name == tool_name)
            schema = tool.output_schema
            for group in ("rules", "all"):
                result = await client.call_tool(tool_name, {"system_id": system_id, "field_groups": [group]})
                assert not result.is_error, result.content
                assert result.content == []
                body = result.structured_content
                Draft202012Validator(schema).validate(body)
                assert body["total"] == 1
                returned, = body["systems"]
                assert returned["system_id"] == system_id
                assert returned["construction_detail"] == "Wood joist floor (dimension lumber)"

    asyncio.run(lookup())


def test_public_catalogs_and_guide(tmp_path):
    terminal, terminal_guide = asyncio.run(inspect_route("terminal", tmp_path / "terminal"))
    beyond, beyond_guide = asyncio.run(inspect_route("beyond", tmp_path / "beyond"))

    assert terminal_guide in beyond_guide
    assert set(beyond) - set(terminal) == CONNECT_TOOLS
    assert set(terminal) <= set(beyond)
    for name, tool in beyond.items():
        routed = name not in UNROUTED_TOOLS
        inputs = tool["inputSchema"]
        assert ("connection_id" in inputs["properties"]) == routed, name
        assert ("connection_id" in inputs.get("required", [])) == routed, name
        if routed:
            connection = Draft202012Validator(inputs["properties"]["connection_id"])
            assert connection.is_valid(CONNECTION_ID)
            assert not connection.is_valid(CONNECTION_ID.upper())
            assert not connection.is_valid(CONNECTION_ID[1:])
        if name in terminal:
            assert tool["description"] == terminal[name]["description"], name
            assert tool["outputSchema"] == terminal[name]["outputSchema"], name
            assert tool.get("annotations") == terminal[name].get("annotations"), name
            compare_inputs(name, terminal[name]["inputSchema"], inputs)

    for tool in (*terminal.values(), *beyond.values()):
        Draft202012Validator.check_schema(tool["inputSchema"])
        output = tool["outputSchema"]
        Draft202012Validator.check_schema(output)
        result = output.get("properties", {}).get("result", {})
        assert "contentSchema" not in result

    baseline = json.loads(SCHEMA_BASELINE.read_text(encoding="utf-8"))
    assert schema_baseline(terminal) == baseline
    published = CATALOG_SNAPSHOT.read_text(encoding="utf-8")
    assert published == render_catalogs(beyond, terminal)


def test_terminal_include_text_response_mode_over_stdio(tmp_path):
    params = stdio_parameters("terminal", tmp_path)
    assert params.env is not None
    params.env["RHINOBEYOND_TEST_RESPONSE_MODE"] = "include_text"

    async def check():
        async with open_stdio(params) as (client, _):
            basic = await client.call_tool(POLICY_TOOL, {"policy": "basic"})
            assert not basic.is_error, basic.content
            assert basic.structured_content["selected_policy"] == "basic"
            assert len(basic.content) == 1 and basic.content[0].type == "text"
            assert json.loads(basic.content[0].text) == basic.structured_content

            about = await client.call_tool(POLICY_TOOL, {"policy": "about-rhino"})
            assert not about.is_error, about.content
            assert about.structured_content["selected_policy"] == "about-rhino"
            assert len(about.content) == 1 and about.content[0].type == "text"
            assert json.loads(about.content[0].text) == about.structured_content

            rejected = await client.call_tool("plan_02-create", {
                "target": "plan", "title": "Review", "goal": "Review the entrance", "scene_id": "obsolete",
            })
            assert rejected.is_error
            assert len(rejected.content) == 1 and rejected.content[0].type == "text"
            assert json.loads(rejected.content[0].text) == rejected.structured_content
            assert rejected.structured_content["error_code"] == "invalid_arguments"

    asyncio.run(check())


@pytest.mark.parametrize("route", ["beyond_asset_fixture"])
def test_bound_progress_notification_precedes_result(tmp_path, route, bound_stdio):
    async def check():
        async with bound_stdio() as (client, connection):
            (tmp_path / "wait-for-progress").touch()
            messages = []

            async def progress(elapsed, total, message):
                messages.append((elapsed, total, message))
                (tmp_path / "progress-received").touch()

            result = await client.call_tool("plan_08-list", {**connection, "target": "phase"},
                                            progress_callback=progress)
            assert messages and any(elapsed > 0 and total is None and "대기" in text
                                    for elapsed, total, text in messages)
            assert not result.is_error, result.structured_content

    asyncio.run(check())
