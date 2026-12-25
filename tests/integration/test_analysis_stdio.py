"""Verify Analyze decisions survive both public stdio response boundaries."""
import asyncio
import json

from jsonschema import Draft202012Validator

from bound_server_fixture import ANALYSIS_BEAM, ANALYSIS_COLUMN, ANALYSIS_SHELL, EGRESS_EXIT
from render_tool_declarations import ROOT, open_stdio, stdio_parameters


PROFILES = "analysis_01-list_design_codes"
REPORT = "analysis_04-export_structural_report"
EGRESS = "analysis_05-check_egress"
VALIDATE = "analysis_02-validate_structure"
VISUALIZE = "analysis_03-visualize_structure"


async def inspect_analysis(route, directory):
    params = stdio_parameters(route, directory)
    params.env["RHINO_MCP_CONSTRUCTION_DIR"] = str(ROOT / "src/mcp/profiles/construction_system")
    connection = {}
    if route == "beyond":
        params.args = [*params.args[:4], str(ROOT / "tests/integration/beyond_analysis_fixture.py")]
    async with open_stdio(params) as (client, _):
        if route == "beyond":
            listed = await client.call_tool("connect_01-list_up", {})
            target, = listed.structured_content["targets"]
            bound = await client.call_tool("connect_02-session", {
                "host_id": target["host_id"], "model_path": target["model_path"],
            })
            assert not bound.is_error, bound.content
            connection = {"connection_id": bound.structured_content["connection_id"]}

        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        schemas = {}
        for name in (PROFILES, VALIDATE, VISUALIZE, REPORT, EGRESS):
            schema = tools[name].output_schema
            assert schema is not None
            schemas[name] = schema["properties"]["result"]["contentSchema"]
        assert set(schemas[EGRESS]["properties"]["review_status"]["enum"]) == {
            "pass", "fail", "partial_pass", "unreviewed",
        }

        async def call(name, *, error=False, **arguments):
            result = await client.call_tool(name, {**connection, **arguments})
            assert result.is_error is error, result.content
            serialized = result.structured_content["result"]
            assert result.content[0].text == serialized
            body = json.loads(serialized)
            Draft202012Validator(schemas[name]).validate(body)
            return body

        profiles = await call(PROFILES, field_groups=["parameters"])
        default = next(profile for profile in profiles["profiles"] if profile["id"] == profiles["default"])
        assert default["id"] == "eurocode" and default["deflection_limit_ratio"] == 250

        exits = [{"x_mm": 0, "y_mm": 0, "width_mm": 1000}]
        plan = {"plate_bounds_mm": [0, 0, 10000, 10000], "exits": exits,
                "travel_distances_m": [12], "no_dead_end": True}
        partial = await call(EGRESS, **plan)
        assert (partial["status"], partial["review_status"], partial["passed"]) == ("success", "partial_pass", False)
        checks = {check["check"]: check for check in partial["checks"]}
        assert checks["exit_floor_level"]["status"] == "unreviewed"
        level = {**plan, "floor_name": "1F", "floor_elevation_mm": 0,
                 "exits": [{**exits[0], "z_mm": 0, "object_id": EGRESS_EXIT}]}
        passed = await call(EGRESS, **level)
        assert (passed["review_status"], passed["passed"]) == ("pass", True)
        failed = await call(EGRESS, **{**level, "travel_distances_m": [100]})
        assert (failed["review_status"], failed["passed"]) == ("fail", False)
        outside = await call(EGRESS, error=True, **{**level, "exits": [{**level["exits"][0], "x_mm": -2}]})
        assert outside["status"] == "error" and "review_status" not in outside
        assert outside["invalid_exits"][0]["reason_code"] == "outside_footprint"
        assert outside["invalid_exits"][0]["object_id"] == EGRESS_EXIT

        missing_id = "01020304-0000-0000-0000-000000000005"
        invalid = await call(VALIDATE, error=True, engine="native", guids=[ANALYSIS_BEAM, missing_id])
        assert invalid["execution_status"] == "failed" and "run_id" not in invalid
        assert [(item["guid"], item["reason"]) for item in invalid["invalid_objects"]] == [(missing_id, "missing")]
        structural = await call(VALIDATE, guids=[ANALYSIS_BEAM], engine="native", structure_type="canopy",
                                load_kn=1, material="Concrete", self_weight=False, stability="off")
        assert structural["execution_status"] == "completed" and structural["review_status"] == "partial_pass"
        assert {check["status"] for check in structural["checks"]} >= {"pass", "unreviewed"}
        # Bound exports write into the selected Plan. Reopen the same validation run by ID.
        async def plan(name, **arguments):
            reply = await client.call_tool(name, {**connection, **arguments})
            assert not reply.is_error, reply.content
            return json.loads(reply.content[0].text)

        created = await plan("plan_02-create", request={"target": "plan", "title": "Frame", "goal": "Review frame"})
        plan_id = created["plan"]["plan_id"]
        loop = await plan("plan_03-execute_looping", plan_id=plan_id, artifact_name="frame")
        await plan("plan_10-set_working", plan_id=plan_id, loop_no=loop["loop_no"], step_id=loop["next_step_id"])
        exported = await call(REPORT, run_id=structural["run_id"])
        assert exported["runs"] == 1 and exported["latest_method"] == "native"
        report, = directory.rglob("structural-validation.md")
        assert f"### Run {structural['run_id']}" in report.read_text(encoding="utf-8")
        mode = await call(VISUALIZE, guids=[ANALYSIS_COLUMN], view="buckling", load_kn=10,
                          material="Concrete", self_weight=False, stability="off")
        assert (mode["execution_status"], mode["review_status"], mode["passed"]) == ("completed", "fail", False)
        check = next(check for check in mode["checks"] if check["id"] == "buckling")
        assert check["status"] == "fail" and check["value"] == mode["buckling"]["alpha_cr"] < check["limit"]
        assert "max_displacement_mm" not in mode and "run_id" not in mode
        not_drawn = await call(VISUALIZE, error=True, guids=[missing_id], view="buckling")
        assert not_drawn["execution_status"] == "failed" and "run_id" not in not_drawn
        shell_loads = await call(VISUALIZE, error=True, engine="auto", guids=[ANALYSIS_BEAM, ANALYSIS_SHELL],
                                 floor_dead_kn_m2=1)
        assert (shell_loads["status"], shell_loads.get("error_code")) == ("error", "unsupported_shell_loads")
        assert "run_id" not in shell_loads and "overlay_id" not in shell_loads
        assert "unsupported_shell_loads" in (tools[VISUALIZE].description or "")
        return partial, passed, failed, outside, invalid, mode, not_drawn, shell_loads, {key: structural[key] for key in (
            "execution_status", "review_status", "checks", "counts", "results",
        )}


def test_analysis_verdict_and_error_agree_in_beyond_and_terminal_stdio(tmp_path):
    terminal = asyncio.run(inspect_analysis("terminal", tmp_path / "terminal"))
    beyond = asyncio.run(inspect_analysis("beyond", tmp_path / "beyond"))
    assert terminal == beyond
