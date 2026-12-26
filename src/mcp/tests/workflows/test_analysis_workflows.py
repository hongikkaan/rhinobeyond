from contextlib import closing
from io import StringIO
import json
import math
import socket
import sqlite3
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastmcp import FastMCP

from rhinobeyond.analysis import reports
from rhinobeyond.analysis import structure_study
from rhinobeyond.analysis.tools import register
from rhinobeyond.retrieval_store import RhinoBeyondStore


VALIDATE = "analysis_02-validate_structure"
VISUALIZE = "analysis_03-visualize_structure"
EXPORT = "analysis_04-export_structural_report"
BEAM_ID = str(UUID(int=1))
SECOND_MEMBER_ID = str(UUID(int=2))


def test_export_rejection_can_be_reviewed_again_without_mutating_native_evidence():
    from rhinobeyond.analysis.model_export import classify_export

    model = {"status": "error", "error_code": "invalid_structure_inputs", "message": "Shell",
             "can_fallback_to_karamba": True,
             "invalid_objects": [{"guid": BEAM_ID, "reason": "unsupported_shell", "message": "Shell"}]}
    rejected, note = classify_export(model, [BEAM_ID], "native")
    assert note is None and "can_fallback_to_karamba" not in rejected
    assert rejected["invalid_objects"][0]["reason"] == "unsupported"
    assert classify_export(model, [BEAM_ID], "auto") == (None, "Shell Fell back to the Karamba route.")
    with pytest.raises(ValueError, match="invalid shell-only"):
        classify_export(model, [SECOND_MEMBER_ID], "auto")


def test_panel_buckling_keeps_report_result():
    base, top = [0, 0, 0], [0, 0, 3]
    model = {"status": "ok", "anchor_points": [base],
             "members": [{"source_guids": [BEAM_ID], "points": [base, top],
                          "section": {"shape": "solid_rectangle", "width": 0.05, "height": 0.05}}]}

    def solve(view):
        request = dict(protocol=1, model=model, settings=dict(view=view, material="Concrete", load_kn=10,
                                                            self_weight=False, stability="off"))
        reply = StringIO()
        assert structure_study.main(StringIO(json.dumps(request)), reply) == 0
        return json.loads(reply.getvalue())

    deflection = solve("deflection")
    buckling = solve("buckling")
    assert deflection["validation"]["review_status"] == "partial_pass"
    checks = {check["id"]: check for check in deflection["validation"]["checks"]}
    assert checks["stability"]["status"] == "unreviewed"
    assert buckling["draw"]["review_status"] == "fail"
    assert buckling["draw"]["buckling_alpha"] == buckling["buckling"]["alpha_cr"] < 1
    # FinishNative stores validation as the report's result, not the overlay verdict.
    assert buckling["status"] == deflection["status"]
    for reply in (buckling, deflection):
        reply["validation"]["results"].pop("solve_ms")  # Independent runs have different timings.
    assert buckling["validation"] == deflection["validation"]


def analysis_server(database, bridge, **context):
    server = FastMCP("Analysis workflow")
    dependencies = SimpleNamespace(retrieval_store=RhinoBeyondStore(database), _send_and_receive=bridge, **context)
    reports.register(server, dependencies)
    register(server, dependencies)
    return server


def test_cantilever_report(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    length_m, breadth_m, depth_m = 2.0, 0.3, 0.5
    elasticity_kn_m2, tip_load_kn = 33_000_000, 1.0  # C30/37 in kN and m.
    model = {
        "status": "ok", "strict_native": True, "shells": 0, "tolerance_m": 0.001,
        "max_member_span_m": length_m, "max_span_m": length_m, "anchor_points": [[0, 0, 0]],
        "members": [{"source_guids": [BEAM_ID], "points": [[0, 0, 0], [length_m, 0, 0]],
                     "section": {"shape": "solid_rectangle", "width": breadth_m, "height": depth_m}}],
    }

    def bridge(raw, **_options):
        request = json.loads(raw)
        assert request["type"] == "structure_model" and request["guids"] == [BEAM_ID]
        return json.dumps(model)

    _, result = call_tool(analysis_server(database, bridge), VALIDATE, guids=[BEAM_ID],
                          engine="native", load_kn=tip_load_kn, material="Concrete", self_weight=False,
                          stability="off", structure_type="canopy", detail=True)
    assert result["status"] == "indicative" and result["passed"] is None
    assert result["execution_status"] == "completed" and result["review_status"] == "partial_pass"
    assert result["results"]["analysis_method"] == "native"
    assert result["message"].splitlines()[0] == "Requested: Native / Actual: RhinoBeyond native / Verdict: Partial pass."
    # Euler–Bernoulli displacement of a fixed cantilever with a tip load, in mm.
    inertia_m4 = breadth_m * depth_m**3 / 12
    expected_mm = 1000 * tip_load_kn * length_m**3 / (3 * elasticity_kn_m2 * inertia_m4)
    assert result["results"]["max_deflection_mm"] == pytest.approx(expected_mm, abs=0.0005)
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["deflection"]["status"] == "pass" and checks["deflection"]["unit"] == "mm"
    assert checks["deflection"]["value"] == pytest.approx(expected_mm, abs=0.0005)
    assert checks["deflection"]["limit"] == pytest.approx(8)
    assert checks["capacity"]["status"] == "unreviewed" and "EN 1992" in checks["capacity"]["reason"]
    assert checks["stability"]["status"] == "unreviewed"
    assert result["supports"][0]["sls"]["Fz"] == pytest.approx(tip_load_kn)
    assert result["members"][0]["source_guids"] == [BEAM_ID]
    assert isinstance(result["run_id"], int)

    run, = RhinoBeyondStore(database).list_validation_runs()
    assert run["result"]["passed"] is None
    assert "message" not in run["result"] and run["result"]["checks"] == result["checks"]
    assert run["analysis"]["inputs"]["model"] == model
    assert run["request"]["self_weight"] is False

    def unavailable_bridge(*_args, **_options):
        pytest.fail("Persisted analysis must export without asking Rhino for geometry")

    report = tmp_path / "cantilever.md"
    _, output = call_tool(analysis_server(database, unavailable_bridge), EXPORT, path=str(report))
    assert output["status"] == "executed" and output["runs"] == 1
    markdown = report.read_text(encoding="utf-8")
    assert f"### Run {result['run_id']} — canopy, native (PARTIAL PASS)" in markdown
    assert "deflection: PASS" in markdown and "capacity: UNREVIEWED" in markdown and "EN 1992" in markdown

    second_load_kn = 3.0
    _, second = call_tool(analysis_server(database, bridge), VALIDATE, guids=[BEAM_ID],
                          engine="native", load_kn=second_load_kn, material="Concrete", self_weight=False,
                          stability="off", structure_type="canopy", detail=True)
    assert second["run_id"] > result["run_id"]
    assert second["supports"][0]["sls"]["Fz"] == pytest.approx(second_load_kn)

    export_server = analysis_server(database, unavailable_bridge)
    for wanted, load_kn, other in ((result, tip_load_kn, second), (second, second_load_kn, result)):
        _, output = call_tool(export_server, EXPORT, path=str(report), run_id=wanted["run_id"])
        assert output["status"] == "executed" and output["runs"] == 1
        markdown = report.read_text(encoding="utf-8")
        assert f"### Run {wanted['run_id']} —" in markdown
        assert f"### Run {other['run_id']} —" not in markdown
        assert f"load {load_kn:.1f} kN" in markdown

    _, output = call_tool(export_server, EXPORT, path=str(report), limit=1)
    assert output["status"] == "executed" and output["runs"] == 1
    latest = report.read_text(encoding="utf-8")
    assert f"### Run {second['run_id']} —" in latest
    assert f"### Run {result['run_id']} —" not in latest

    missing_id = second["run_id"] + 1
    _, output = call_tool(export_server, EXPORT, path=str(report), run_id=missing_id)
    assert output["status"] == "error" and str(missing_id) in output["message"]
    assert report.read_text(encoding="utf-8") == latest


@pytest.mark.parametrize(
    ("structure_type", "anchors", "axes", "force", "expected"),
    [
        ("truss", [[-1, 0, 0], [1, 0, 0]], [[[-1, 0, 0], [0, 0, 1]], [[1, 0, 0], [0, 0, 1]]],
         "n_compression_kn", 10.607),
        ("frame", [[0, 0, 0]], [[[0, 0, 0], [2, 0, 0]], [[2, 0, 0], [2, 1, 0]]], "t_max_knm", 7.5),
    ],
)
def test_member_design_forces(tmp_path, call_tool, structure_type, anchors, axes, force, expected):
    guids = [BEAM_ID, SECOND_MEMBER_ID]
    # A symmetric 45° truss splits the factored load over its struts.
    # The offset cantilever transfers half the factored load at a 1 m lever arm.
    members = [{"source_guids": [guid], "points": axis,
                "section": {"shape": "solid_rectangle", "width": 0.3, "height": 0.5}}
               for guid, axis in zip(guids, axes, strict=True)]
    if structure_type == "truss":
        for member in members:
            member["release"] = "pinned"
    model = {"status": "ok", "strict_native": True, "shells": 0, "anchor_points": anchors, "members": members}
    server = analysis_server(tmp_path / "project.sqlite3", lambda *_args, **_options: json.dumps(model))
    _, result = call_tool(server, VALIDATE, guids=guids, engine="native", load_kn=10, self_weight=False,
                          stability="off", structure_type=structure_type, detail=True)
    member = result["members"][0]
    assert member[force] == pytest.approx(expected, abs=0.001)
    assert member["n_tension_kn"] == 0
    assert member["section"] and member["governing_check"] and member["governing_combination"]


def test_invalid_model_has_no_run(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"

    def bridge(raw, **_options):
        assert json.loads(raw)["type"] == "structure_model"
        return json.dumps({"status": "ok", "strict_native": True, "members": []})

    server = analysis_server(database, bridge)
    _, result = call_tool(server, VALIDATE, guids=[BEAM_ID], engine="native")
    assert result["status"] == "error"
    assert "run_id" not in result
    assert RhinoBeyondStore(database).list_validation_runs() == []
    assert result["message"].splitlines() == [
        "Requested: Native / Actual: No calculation result / Verdict: Not assessed.",
        "No line members found for the given GUIDs.",
    ]
    report = tmp_path / "invalid.md"
    assert call_tool(server, EXPORT, path=str(report))[1]["status"] == "error"
    assert not report.exists()


@pytest.mark.parametrize("tool", [VALIDATE, VISUALIZE])
@pytest.mark.parametrize("reason", ["missing", "unsupported", "unconvertible"])
def test_bad_input_does_not_analyse_the_other_members(tmp_path, call_tool, tool, reason):
    database = tmp_path / "project.sqlite3"
    issues = [{"guid": SECOND_MEMBER_ID, "reason": reason, "message": f"Object is {reason}."}]

    def bridge(raw, **_options):
        assert json.loads(raw) == {"type": "structure_model", "guids": [BEAM_ID, SECOND_MEMBER_ID], "strict_native": True}
        return json.dumps({"status": "error", "error_code": "invalid_structure_inputs",
                           "message": "Some objects cannot be analysed.", "invalid_objects": issues})

    server = analysis_server(database, bridge)
    _, result = call_tool(server, tool, guids=[BEAM_ID, SECOND_MEMBER_ID], engine="auto")
    assert result["status"] == "error" and result["execution_status"] == "failed"
    assert result["invalid_objects"] == issues and "run_id" not in result
    assert RhinoBeyondStore(database).list_validation_runs() == []


@pytest.mark.parametrize("guid", [BEAM_ID, "{" + BEAM_ID + "}", "{0x0,0x0,0x0,{0x0,0x0,0x0,0x0,0x0,0x0,0x0,0x1}}"])
def test_auto_preserves_shell_only_fallback_but_native_reports_issue(tmp_path, call_tool, guid):
    issue = {"guid": guid, "reason": "unsupported_shell",
             "message": "The native frame solver does not analyse shell geometry. Provide member axes or prismatic members."}

    def bridge(raw, **_options):
        request = json.loads(raw)
        if request["type"] == "structure_model":
            return json.dumps({"status": "error", "error_code": "invalid_structure_inputs", "message": issue["message"],
                               "invalid_objects": [issue], "can_fallback_to_karamba": True})
        if request["type"] == "structure_view":
            return json.dumps({"status": "pass", "analysis_method": "api"})
        assert request["type"] == "validate"
        return json.dumps({"status": "pass", "passed": True, "results": {"analysis_method": "api"}})

    server = analysis_server(tmp_path / "project.sqlite3", bridge)
    explicit, native = call_tool(server, VALIDATE, guids=[guid], engine="native")
    assert explicit.is_error and native["invalid_objects"] == [dict(issue, reason="unsupported")]
    _, fallback = call_tool(server, VALIDATE, guids=[guid], engine="auto")
    assert fallback["results"]["analysis_method"] == "api"
    assert fallback["message"] == "Requested: Auto / Actual: Karamba API / Verdict: Pass."
    assert any("Fell back" in warning for warning in fallback["warnings"])
    _, drawing = call_tool(server, VISUALIZE, guids=[guid], engine="auto")
    assert drawing["analysis_method"] == "api" and any("Fell back" in w for w in drawing["warnings"])


@pytest.mark.parametrize(("options", "load_kind"), [
    ({"floor_load_kn_m2": 2, "floor_dead_kn_m2": 1}, "floor"),
    ({"floor_dead_kn_m2": 1}, "floor"),
    ({"asset_loads": True}, "asset"),
])
def test_shell_view_rejects_unapplied_loads(tmp_path, call_tool, options, load_kind):
    database = tmp_path / "project.sqlite3"
    (tmp_path / "structural-loads.json").write_text('{"assets": {}}', encoding="utf-8")
    calls = []
    guids = [BEAM_ID, SECOND_MEMBER_ID]
    overlay_id = "prior-overlay"

    def bridge(raw, **_options):
        request = json.loads(raw)
        kind = request["type"]
        calls.append(kind)
        if kind == "asset_placements":
            return json.dumps({"status": "ok", "placements": []})
        if kind == "structure_model":
            assert request["strict_native"] and request["guids"] == guids
            return json.dumps({"status": "error", "error_code": "invalid_structure_inputs",
                               "message": "The native frame solver does not analyse shell geometry.",
                               "invalid_objects": [{"guid": SECOND_MEMBER_ID, "reason": "unsupported_shell",
                                                    "message": "Shell needs Karamba."}],
                               "can_fallback_to_karamba": True})
        if kind == "structure_draw":
            assert request["expected_overlay_id"] == overlay_id
        return json.dumps({"status": "pass", "analysis_method": "api", "overlay_id": overlay_id})

    server = analysis_server(database, bridge, GENERATED_LIBRARY_DIR=tmp_path,
                             generated_asset_indexer=SimpleNamespace(get=lambda _: None))
    prior, _ = call_tool(server, VISUALIZE, guids=guids, engine="auto")
    assert not prior.is_error and calls == ["structure_model", "structure_view"]

    calls.clear()
    transport, result = call_tool(server, VISUALIZE, guids=guids, engine="auto", **options)
    assert transport.is_error and result["status"] == "error"
    assert result["error_code"] == "unsupported_shell_loads"
    assert "Karamba" in result["message"] and load_kind in result["message"]
    expected = ["asset_placements"] if options.get("asset_loads") else []
    assert calls == [*expected, "structure_model"]
    assert "run_id" not in result and RhinoBeyondStore(database).list_validation_runs() == []

    calls.clear()
    updated, _ = call_tool(server, VISUALIZE, reanalyze=False)
    assert not updated.is_error and calls == ["structure_draw"]


def test_native_view_applies_requested_loads(tmp_path, call_tool):
    asset_id = "fixture-chair"
    (tmp_path / "structural-loads.json").write_text(
        json.dumps({"assets": {asset_id: {"self_kg": 25, "use_kg": 80}}}), encoding="utf-8")
    corners = [[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0]]
    guids = [str(UUID(int=i)) for i in range(1, len(corners) + 1)]
    model = {"status": "ok", "strict_native": True, "anchor_points": corners[:1],
             "members": [{"source_guids": [guid], "points": [start, end],
                          "section": {"shape": "solid_rectangle", "width": 0.3, "height": 0.5}}
                         for guid, start, end in zip(guids, corners, corners[1:] + corners[:1], strict=True)]}
    draws = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        kind = request["type"]
        if kind == "asset_placements":
            return json.dumps({"status": "ok", "placements": [
                {"asset_id": asset_id, "min": [0.75, 0.75, 0], "max": [1.25, 1.25, 1]}]})
        if kind == "structure_model":
            return json.dumps(model)
        assert kind == "structure_draw"
        draws.append(request)
        return json.dumps({"status": "pass", "analysis_method": "native"})

    server = analysis_server(tmp_path / "project.sqlite3", bridge, GENERATED_LIBRARY_DIR=tmp_path,
                             generated_asset_indexer=SimpleNamespace(get=lambda _: None))
    inputs = dict(guids=guids, engine="auto", stability="off", self_weight=False)
    _, unloaded = call_tool(server, VISUALIZE, **inputs)
    transport, result = call_tool(server, VISUALIZE, **inputs,
                                  floor_load_kn_m2=2, floor_dead_kn_m2=1, asset_loads=True)
    assert not transport.is_error and result["analysis_method"] == "native"
    assert result["execution_status"] == "completed", result
    baseline, loaded = draws
    assert "load_label" not in baseline
    assert "floor 3 kN/m2 x 4 m2" in loaded["load_label"]
    assert "1 assets 1.0 kN" in loaded["load_label"]
    assert result["max_displacement_mm"] > unloaded["max_displacement_mm"]


@pytest.mark.parametrize("tool", [VALIDATE, VISUALIZE])
@pytest.mark.parametrize("case", ["null", "missing", "mixed", "wrong_id", "bad_id", "zero_id", "bad_message", "point_cloud"])
def test_rejects_unconfirmed_shell_fallback(tmp_path, call_tool, tool, case):
    database = tmp_path / "project.sqlite3"
    calls = []
    bad_id = "-" + BEAM_ID  # UUID() alone would accept this invalid GUID format.
    empty_id = str(UUID(int=0))
    requested = [BEAM_ID, SECOND_MEMBER_ID]
    issue = {"guid": BEAM_ID, "reason": "unsupported_shell", "message": "Shell needs Karamba."}
    point_cloud = {"guid": SECOND_MEMBER_ID, "reason": "unsupported", "message": "Unsupported geometry type: PointCloud."}
    missing = {"guid": SECOND_MEMBER_ID, "reason": "missing", "message": "Object not found."}
    issues = {
        "null": [None],
        "missing": [missing],
        "mixed": [issue, missing],
        "wrong_id": [dict(issue, guid=str(UUID(int=3)))],
        "bad_id": [dict(issue, guid=bad_id)],
        "zero_id": [dict(issue, guid=empty_id)],
        "bad_message": [dict(issue, message=" ")],
        "point_cloud": [point_cloud],
    }[case]
    if case == "bad_id":
        requested.append(bad_id)
    if case == "zero_id":
        requested.append(empty_id)

    def bridge(raw, **_options):
        kind = json.loads(raw)["type"]
        calls.append(kind)
        if kind != "structure_model":
            return json.dumps({"status": "pass", "results": {"analysis_method": "api"}})
        return json.dumps({"status": "error", "error_code": "invalid_structure_inputs",
                           "message": "Invalid structural inputs.", "invalid_objects": issues,
                           "can_fallback_to_karamba": True})

    transport, result = call_tool(analysis_server(database, bridge), tool, guids=requested, engine="auto")
    assert transport.is_error and result["execution_status"] == "failed"
    assert calls == ["structure_model"]
    assert "run_id" not in result and RhinoBeyondStore(database).list_validation_runs() == []


@pytest.mark.parametrize("tool", [VALIDATE, VISUALIZE])
@pytest.mark.parametrize("export", [
    "timeout", "error", "invalid_json", "old", "empty", "wrong_members", "unusable_member", "incomplete_shell_rejection",
])
def test_native_export_failure_stops_auto(tmp_path, call_tool, tool, export):
    database = tmp_path / "project.sqlite3"
    calls = []

    def bridge(raw, **_options):
        kind = json.loads(raw)["type"]
        calls.append(kind)
        if kind != "structure_model":
            return json.dumps({"status": "pass", "results": {"analysis_method": "api"}})
        if export == "timeout":
            raise socket.timeout()
        if export == "invalid_json":
            return "{"
        return json.dumps({
            "error": {"status": "error", "message": "Export failed."},
            "old": {"status": "ok", "members": []},
            "empty": {"status": "ok", "strict_native": True, "members": []},
            "wrong_members": {"status": "ok", "strict_native": True, "members": "invalid"},
            "unusable_member": {"status": "ok", "strict_native": True,
                                "members": [{"source_guids": [BEAM_ID], "points": [[0, 0, 0], [0, 0, 0]]}]},
            "incomplete_shell_rejection": {"status": "error", "error_code": "invalid_structure_inputs",
                                           "message": "Unknown rejection.", "can_fallback_to_karamba": True},
        }[export])

    transport, result = call_tool(analysis_server(database, bridge), tool, guids=[BEAM_ID], engine="auto")
    assert transport.is_error and result["execution_status"] == "failed"
    assert "run_id" not in result and RhinoBeyondStore(database).list_validation_runs() == []
    assert calls == ["structure_model"]


@pytest.mark.parametrize("failure", ["timeout", "error", "invalid_json", "invalid_status", "unexpected_clear"])
def test_native_draw_failure_stops_auto(tmp_path, call_tool, failure):
    model = {"status": "ok", "strict_native": True, "anchor_points": [[0, 0, 0]],
             "members": [{"source_guids": [BEAM_ID], "points": [[0, 0, 0], [2, 0, 0]]}]}
    calls = []

    def bridge(raw, **_options):
        kind = json.loads(raw)["type"]
        calls.append(kind)
        if kind == "structure_model":
            return json.dumps(model)
        if kind != "structure_draw":
            return json.dumps({"status": "pass", "analysis_method": "api"})
        if failure == "timeout":
            raise socket.timeout()
        if failure == "invalid_json":
            return "{"
        return json.dumps({
            "error": {"status": "error", "message": "Draw failed."},
            "invalid_status": {"status": []},
            "unexpected_clear": {"status": "cleared"},
        }[failure])

    database = tmp_path / "project.sqlite3"
    transport, result = call_tool(analysis_server(database, bridge), VISUALIZE, guids=[BEAM_ID], engine="auto")
    assert transport.is_error and "run_id" not in result
    assert calls == ["structure_model", "structure_draw"]
    assert RhinoBeyondStore(database).list_validation_runs() == []


@pytest.mark.parametrize(("tool", "kind"), [(VALIDATE, "validate"), (VISUALIZE, "structure_view")])
def test_explicit_karamba_needs_no_export(tmp_path, call_tool, tool, kind):
    def bridge(raw, **_options):
        assert json.loads(raw)["type"] == kind
        return json.dumps({"status": "pass", "analysis_method": "api", "results": {"analysis_method": "api"}})

    _, result = call_tool(analysis_server(tmp_path / "project.sqlite3", bridge), tool,
                          guids=[BEAM_ID], engine="karamba")
    assert result["status"] == "pass"
    assert (result if tool == VISUALIZE else result["results"])["analysis_method"] == "api"
    if tool == VALIDATE:
        assert result["message"] == "Requested: Karamba / Actual: Karamba API / Verdict: Pass."


@pytest.mark.parametrize(("method", "confidence", "status", "utilization", "actual", "verdict_label"), [
    ("rule_based", "low", "pass", 0.4, "Rule-based estimate (not FEA)", "Estimate verdict"),
    ("rule_based", "low", "fail", 1.2, "Rule-based estimate (not FEA)", "Estimate verdict"),
    ("template", "medium", "fail", 1.2, "Audited template", "Verdict"),
])
def test_karamba_request_labels_fallback(tmp_path, call_tool, method, confidence, status, utilization, actual,
                                        verdict_label):
    database = tmp_path / "project.sqlite3"
    metrics = {"analysis_method": method, "max_deflection_mm": 1.2,
               "deflection_limit_mm": 8.0, "utilization_ratio": utilization}
    verdict = "Configured checks satisfied." if status == "pass" else "Utilization exceeds 1.0."
    reply = {"status": status, "passed": status == "pass", "confidence": confidence, "results": metrics,
             "verdict": verdict, "warnings": ["Karamba API unavailable."]}
    expected_inputs = {"type": "validate", "guids": [BEAM_ID], "structure_type": "beam",
                       "load_kn": 3.0, "material": "Timber"}

    def bridge(raw, **_options):
        assert json.loads(raw) == expected_inputs
        return json.dumps(reply)

    transport, result = call_tool(analysis_server(database, bridge), VALIDATE,
                                  guids=[BEAM_ID], engine="karamba", load_kn=3.0, material="Timber")
    assert not transport.is_error
    assert {key: result[key] for key in reply if key != "verdict"} == {
        key: value for key, value in reply.items() if key != "verdict"
    }
    run, = RhinoBeyondStore(database).list_validation_runs(run_id=result["run_id"])
    assert run["request"]["engine"] == "karamba" and run["request"]["load_kn"] == 3.0
    assert run["analysis"]["engine"] == method
    assert run["analysis"]["inputs"] == dict(expected_inputs, fixed_rotations=True, self_weight=True)
    assert run["result"] == reply
    assert next(iter(result)) == "message"
    assert result["message"].splitlines() == [
        f"Requested: Karamba / Actual: {actual} / {verdict_label}: {status.capitalize()}.", verdict,
    ]


@pytest.mark.parametrize(("status", "verdict"), [
    ("unavailable", "Karamba could not solve this setup. No estimate was substituted."),
    ("error", "No valid geometry found for the given GUIDs."),
])
def test_karamba_without_result_ignores_default_method(tmp_path, call_tool, status, verdict):
    database = tmp_path / "project.sqlite3"

    def bridge(raw, **_options):
        assert json.loads(raw) == {"type": "validate", "guids": [BEAM_ID], "structure_type": "beam",
                                   "load_kn": 3.0, "material": "Timber", "self_weight": False}
        # The bridge initializes this method before it attempts a calculation.
        return json.dumps({"status": status, "passed": False, "verdict": verdict, "results": {
            "analysis_method": "rule_based", "max_deflection_mm": 0, "displacement_available": False,
            "utilization_ratio": 0, "utilization_available": False,
        }})

    transport, result = call_tool(analysis_server(database, bridge), VALIDATE,
                                  guids=[BEAM_ID], engine="karamba", load_kn=3.0, material="Timber",
                                  self_weight=False)
    assert transport.is_error == (status == "error")
    assert result["status"] == status and result["passed"] is False
    assert "run_id" not in result and RhinoBeyondStore(database).list_validation_runs() == []
    assert result["message"].splitlines() == [
        "Requested: Karamba / Actual: No calculation result / Verdict: Not assessed.", verdict,
    ]
    assert result["results"] == {}


def test_explicit_support_must_reach_an_analysis_node(tmp_path, call_tool):
    model = {"status": "ok", "strict_native": True, "tolerance_m": 0.001,
             "members": [{"source_guids": [BEAM_ID], "points": [[0, 0, 0], [2, 0, 0]]}],
             "anchor_guids": [SECOND_MEMBER_ID], "anchor_points": [[0, 1, 0]]}
    server = analysis_server(tmp_path / "project.sqlite3", lambda *_args, **_options: json.dumps(model))

    for tool in (VALIDATE, VISUALIZE):
        _, result = call_tool(server, tool, guids=[BEAM_ID, SECOND_MEMBER_ID], engine="native")
        assert result["status"] == "error" and "run_id" not in result
        [issue] = result["invalid_objects"]
        assert issue["guid"] == SECOND_MEMBER_ID and issue["reason"] == "unconvertible"
        assert "nearest node" in issue["message"]


def test_response_overlay_and_report_share_counts_precision_and_verdict(tmp_path, call_tool):
    # One authored curve split into two solver elements, with a separate support GUID.
    model = {
        "status": "ok", "strict_native": True, "input_object_count": 2, "member_count": 1, "shells": 0,
        "max_member_span_m": 2, "max_span_m": 2,
        "anchor_guids": [SECOND_MEMBER_ID], "anchor_points": [[0, 0, 0]],
        "members": [
            {"source_guids": [BEAM_ID], "points": [[0, 0, 0], [1, 0, 0]],
             "section": {"shape": "solid_rectangle", "width": 0.3, "height": 0.5}},
            {"source_guids": [BEAM_ID], "points": [[1, 0, 0], [2, 0, 0]],
             "section": {"shape": "solid_rectangle", "width": 0.3, "height": 0.5}},
        ],
    }
    draw_commands = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        if request["type"] == "structure_model":
            return json.dumps(model)
        assert request["type"] == "structure_draw"
        draw_commands.append(request)
        return json.dumps({"status": "pass", "analysis_method": "native", "overlay_id": "test-overlay"})

    server = analysis_server(tmp_path / "project.sqlite3", bridge)
    args = dict(guids=[BEAM_ID, SECOND_MEMBER_ID], engine="native", load_kn=0.001, material="Concrete",
                self_weight=False, stability="off")
    _, run = call_tool(server, VALIDATE, **args)
    _, drawing = call_tool(server, VISUALIZE, **args)
    counts = {"input_objects": 2, "members": 1, "supports": 1, "solver_elements": 2}
    assert run["counts"] == drawing["counts"] == draw_commands[0]["result"]["counts"] == counts
    physical_mm = run["results"]["max_deflection_mm"]
    assert 0 < physical_mm < 0.001
    assert drawing["max_displacement_mm"] == draw_commands[0]["result"]["max_displacement_mm"] == physical_mm
    assert drawing["checks"] == run["checks"]
    assert draw_commands[0]["review_status"] == drawing["review_status"] == run["review_status"] == "partial_pass"
    assert drawing["status"] == "indicative" and drawing["passed"] is None

    report = tmp_path / "model.md"
    assert call_tool(server, EXPORT, path=str(report))[1]["status"] == "executed"
    markdown = report.read_text(encoding="utf-8")
    assert f"{physical_mm:.6g}" in markdown
    assert "| 2 | 1 | 1 | 2 | PARTIAL PASS |" in markdown


def test_deflection_overlay_uses_review_samples(tmp_path, call_tool):
    # A propped cantilever under self-weight peaks off-center, where the grids differ.
    start, end = [0, 0, 0], [4, 0, 0]
    model = {"status": "ok", "strict_native": True, "anchor_points": [start, end],
             "members": [{"source_guids": [BEAM_ID], "points": [start, end], "release": "pinned_end",
                          "curve_start_m": start, "curve_end_m": end,
                          "section": {"shape": "solid_rectangle", "width": 0.1, "height": 0.2}}]}
    draw_commands = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        if request["type"] == "structure_model":
            return json.dumps(model)
        assert request["type"] == "structure_draw"
        draw_commands.append(request)
        return json.dumps({"status": "indicative", "overlay_id": "deflection-overlay"})

    database = tmp_path / "project.sqlite3"
    server = analysis_server(database, bridge)
    args = dict(guids=[BEAM_ID], load_kn=0, material="Concrete", stability="off")
    _, validation = call_tool(server, VALIDATE, **args)
    _, drawing = call_tool(server, VISUALIZE, **args)
    _, replay = call_tool(server, VISUALIZE, run_id=validation["run_id"])
    current_mesh, saved_mesh = [command["result"]["elements"][0]["samples_m"] for command in draw_commands]
    assert len(current_mesh) == len(saved_mesh) == 11
    assert current_mesh == saved_mesh
    displayed_max = 1000 * max(math.hypot(*p) for p in current_mesh)
    assert displayed_max == pytest.approx(validation["results"]["max_deflection_mm"], abs=1e-10)
    assert drawing["max_displacement_mm"] == replay["max_displacement_mm"] == validation["results"]["max_deflection_mm"]
    assert len(RhinoBeyondStore(database).list_validation_runs()) == 1


def test_failed_history_write_has_no_run_id(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"

    def bridge(raw, **_options):
        assert json.loads(raw)["type"] == "validate"
        return json.dumps({"status": "indicative", "run_id": 42})

    server = analysis_server(database, bridge)
    # Force the real store to reject the write after analysis completes.
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("""
            CREATE TRIGGER reject_validation_run BEFORE INSERT ON validation_runs
            BEGIN SELECT RAISE(ABORT, 'History unavailable'); END
        """)

    _, result = call_tool(server, VALIDATE, guids=[BEAM_ID], engine="karamba")
    assert result["status"] == "indicative"
    assert "run_id" not in result

    report = tmp_path / "unstored.md"
    _, output = call_tool(server, EXPORT, path=str(report))
    assert output["status"] == "error"
    assert not report.exists()


def test_display_only_requires_an_overlay_owned_by_the_session(tmp_path, call_tool):
    def bridge(*_args, **_options):
        pytest.fail("An unrecognized overlay must not be updated")

    server = analysis_server(tmp_path / "project.sqlite3", bridge)
    transport, result = call_tool(server, VISUALIZE, reanalyze=False)
    assert transport.is_error and result["error_code"] == "overlay_changed"


@pytest.mark.parametrize(("load_kn", "expected"), [(1, "partial_pass"), (1000, "fail")])
def test_replay_in_a_new_session_preserves_the_saved_result(tmp_path, call_tool, load_kn, expected):
    model = {"status": "ok", "strict_native": True, "input_object_count": 2, "member_count": 1,
             "anchor_guids": [SECOND_MEMBER_ID], "anchor_points": [[0, 0, 0]], "max_member_span_m": 2,
             "members": [{"source_guids": [BEAM_ID], "points": [[0, 0, 0], [2, 0, 0]],
                          "section": {"shape": "solid_rectangle", "width": 0.3, "height": 0.5}}]}
    database = tmp_path / "project.sqlite3"
    validating = analysis_server(database, lambda *_args, **_options: json.dumps(model))
    _, run = call_tool(validating, VALIDATE, guids=[BEAM_ID, SECOND_MEMBER_ID], engine="native", material="Concrete",
                       self_weight=False, load_kn=load_kn, stability="off")
    assert run["review_status"] == expected
    overlay_id = "saved-overlay"
    calls = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        calls.append(request)
        if request.get("clear"):
            return json.dumps({"status": "cleared"})
        assert request["type"] == "structure_draw"
        if request.get("expected_overlay_id") and request["expected_overlay_id"] != overlay_id:
            return json.dumps({"status": "error", "error_code": "overlay_changed", "message": "Overlay was replaced."})
        return json.dumps({"status": "pass", "analysis_method": "native", "overlay_id": overlay_id, "scale": request.get("scale", 1)})

    replaying = analysis_server(database, bridge)
    _, replay = call_tool(replaying, VISUALIZE, run_id=run["run_id"], color_by="utilization")
    assert replay["run_id"] == run["run_id"] and replay["review_status"] == expected
    assert replay["max_displacement_mm"] == run["results"]["max_deflection_mm"]
    assert replay["checks"] == run["checks"] and replay["passed"] == run["passed"]
    assert calls[0]["load_kn"] == load_kn and calls[0]["material"] == "Concrete"
    assert calls[0]["result"]["elements"][0]["source_guids"] == [BEAM_ID]

    _, updated = call_tool(replaying, VISUALIZE, reanalyze=False, scale=42)
    assert updated["scale"] == 42 and updated["run_id"] == run["run_id"] and updated["review_status"] == expected
    assert calls[-1] == {"scale": 42, "type": "structure_draw", "expected_overlay_id": overlay_id}

    call_tool(replaying, VISUALIZE, reanalyze=False, scale=None)
    assert calls[-1] == {"scale": None, "type": "structure_draw", "expected_overlay_id": overlay_id}

    overlay_id = "an-overlapping-session-result"
    transport, rejected = call_tool(replaying, VISUALIZE, reanalyze=False, scale=18)
    assert transport.is_error and rejected["error_code"] == "overlay_changed" and "run_id" not in rejected

    assert call_tool(replaying, VISUALIZE, run_id=run["run_id"])[1]["run_id"] == run["run_id"]
    assert call_tool(replaying, VISUALIZE, clear=True)[1]["status"] == "cleared"
    assert call_tool(replaying, VISUALIZE, reanalyze=False)[1]["status"] == "error"
    assert call_tool(replaying, VISUALIZE, run_id=run["run_id"], guids=[BEAM_ID])[1]["status"] == "error"
    assert call_tool(replaying, VISUALIZE, run_id=run["run_id"] + 1)[1]["status"] == "error"
    assert len(RhinoBeyondStore(database).list_validation_runs()) == 1


def test_incomplete_legacy_run_remains_exportable_with_unknown_counts(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    run_id = RhinoBeyondStore(database).record_validation_run({}, {"status": "indicative", "verdict": "Original verdict",
        "results": {"analysis_method": "native", "max_deflection_mm": 0.021}}, [BEAM_ID, SECOND_MEMBER_ID])
    server = analysis_server(database, lambda *_args, **_options: pytest.fail("Legacy history must not query Rhino"))
    report = tmp_path / "historical.md"

    transport, result = call_tool(server, VISUALIZE, run_id=run_id)
    assert transport.is_error and result["error_code"] == "run_not_replayable"

    assert call_tool(server, EXPORT, path=str(report), run_id=run_id)[1]["status"] == "executed"
    markdown = report.read_text(encoding="utf-8")
    assert "0.021" in markdown and "Original verdict" in markdown
    assert "| 2 | — | — | — | INDICATIVE |" in markdown


def test_replay_keeps_recorded_buckling_factor_across_uls_cases(tmp_path, call_tool):
    # The two ULS combinations require refinement of different compression members.
    anchors = [[0, 0, 0], [3, 0, 0]]
    supports = [str(UUID(int=3)), str(UUID(int=4))]
    members = [BEAM_ID, SECOND_MEMBER_ID]
    model = {
        "status": "ok", "strict_native": True, "input_object_count": 4, "member_count": 2,
        "anchor_guids": supports, "anchor_points": anchors, "max_member_span_m": 2,
        "members": [{"source_guids": [guid], "points": [base, [base[0], 0, 2]],
                     "section": {"shape": "solid_rectangle", "width": width, "height": width}}
                    for base, guid, width in zip(anchors, members, [0.25, 0.013], strict=True)],
    }
    database = tmp_path / "project.sqlite3"
    validating = analysis_server(database, lambda *_args, **_options: json.dumps(model))
    _, run = call_tool(validating, VALIDATE, guids=members + supports, engine="native", load_kn=0.07,
                       material="Steel", uls_combination="6.10ab")
    [stored] = RhinoBeyondStore(database).list_validation_runs(run_id=run["run_id"])
    factors = stored["result"]["results"]["stability"]["alpha_cr"]
    assert factors == {"ULS 6.10a": pytest.approx(6.436, abs=0.002), "ULS 6.10b": pytest.approx(4.978, abs=0.002)}

    def bridge(raw, **_options):
        request = json.loads(raw)
        assert request["type"] == "structure_draw"
        assert request["buckling_alpha"] == pytest.approx(factors["ULS 6.10a"], abs=0.0005)
        return json.dumps({"status": "pass", "analysis_method": "native", "overlay_id": "buckling-overlay"})

    _, drawing = call_tool(analysis_server(database, bridge), VISUALIZE, run_id=run["run_id"], view="buckling")
    assert drawing["buckling"] == {"alpha_cr": factors["ULS 6.10a"], "combination": "ULS 6.10a"}
    assert drawing["review_status"] == run["review_status"]
    assert "max_displacement_mm" not in drawing


@pytest.mark.parametrize(("load_kn", "span_m", "buckles", "expected"), [
    (10, 3, True, "fail"),
    (3.142, 3, True, "fail"),
    (3.14, 3, False, "partial_pass"),
    (3.14, 0.01, False, "fail"),
])
def test_buckling_view_prioritizes_confirmed_failure(tmp_path, call_tool, load_kn, span_m, buckles, expected):
    base, top = [0, 0, 0], [0, 0, 3]
    model = {"status": "ok", "strict_native": True, "anchor_points": [base],
             "members": [{"source_guids": [BEAM_ID], "points": [base, top],
                          "section": {"shape": "solid_rectangle", "width": 0.05, "height": 0.05}}]}
    draw_commands = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        if request["type"] == "structure_model":
            return json.dumps(model)
        assert request["type"] == "structure_draw"
        draw_commands.append(request)
        return json.dumps({"status": "indicative", "overlay_id": "buckling-overlay"})

    database = tmp_path / "project.sqlite3"
    server = analysis_server(database, bridge)
    args = dict(guids=[BEAM_ID], load_kn=load_kn, span_m=span_m, material="Concrete", self_weight=False, stability="off")
    _, validation = call_tool(server, VALIDATE, **args)
    stored = RhinoBeyondStore(database).list_validation_runs()
    _, drawing = call_tool(server, VISUALIZE, view="buckling", **args)
    _, updated = call_tool(server, VISUALIZE, reanalyze=False, scale=10)
    draw = draw_commands[0]
    alpha = draw["buckling_alpha"]
    assert draw["review_status"] == drawing["review_status"] == updated["review_status"] == expected
    assert drawing["execution_status"] == "completed" and "max_displacement_mm" not in drawing
    assert (alpha <= 1) == buckles and drawing["buckling"]["alpha_cr"] == alpha
    if load_kn != 10:
        assert round(alpha, 3) == 1  # Display rounding must not decide the verdict.
    checks = {check["id"]: check for check in drawing["checks"]}
    if buckles:
        assert drawing["status"] == "fail" and drawing["passed"] is False
        assert checks["buckling"]["status"] == "fail"
        assert checks["buckling"]["value"] == alpha and checks["buckling"]["limit"] == 1
    if span_m < 1:
        assert checks["deflection"]["status"] == "fail"
    assert updated["checks"] == drawing["checks"]
    assert not buckles or validation["review_status"] == "partial_pass"
    assert RhinoBeyondStore(database).list_validation_runs() == stored
