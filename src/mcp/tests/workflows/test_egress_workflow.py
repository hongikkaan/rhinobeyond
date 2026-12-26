import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastmcp import FastMCP

from rhinobeyond.analysis.egress.tools import register
from rhinobeyond.research.library import ConstructionLibrary


EGRESS = "analysis_05-check_egress"
BOUNDS = [0, 0, 30000, 24000]
FOOTPRINT = [[0, 0], [30000, 0], [30000, 12000], [18000, 12000], [18000, 24000], [0, 24000]]
FLOOR = {"floor_name": "1F", "floor_elevation_mm": 0}
FIRST, SECOND, THIRD, FOURTH, MISSING = (str(UUID(int=n)) for n in range(1, 6))


def egress_server(bridge=None):
    manifest = Path(__file__).resolve().parents[2] / "profiles" / "construction_system"
    server = FastMCP("Egress workflow")
    register(server, SimpleNamespace(construction_library=ConstructionLibrary(manifest),
                                     _send_and_receive=bridge))
    return server


def test_legacy_exit_outside_bounds(call_tool):
    result, evidence = call_tool(egress_server(), EGRESS, plate_bounds_mm=BOUNDS,
                                 exits=[{"x_mm": 0, "y_mm": 0, "width_mm": 900},
                                        {"x_mm": 31000, "y_mm": 0, "width_mm": 900}])
    assert result.is_error and evidence["status"] == "error"
    assert evidence["error_code"] == "invalid_exits"
    [outside] = evidence["invalid_exits"]
    assert outside["index"] == 1 and outside["reason_code"] == "outside_footprint"
    assert outside["x_mm"] == 31000 and "object_id" not in outside


def test_legacy_xy_floor_unreviewed(call_tool):
    result, evidence = call_tool(egress_server(), EGRESS, plate_bounds_mm=BOUNDS,
                                 exits=[{"x_mm": 0, "y_mm": 0, "width_mm": 900},
                                        {"x_mm": 30000, "y_mm": 0, "width_mm": 900}],
                                 travel_distances_m=[15], no_dead_end=True)
    assert not result.is_error and evidence["status"] == "executed"
    assert evidence["footprint_source"] == "bounds"
    assert evidence["passed"] is False and evidence["review_status"] == "partial_pass"
    checks = {item["check"]: item for item in evidence["checks"]}
    assert checks["exit_floor_level"]["status"] == "unreviewed"
    assert "elevation" in checks["exit_floor_level"]["reason"]
    assert checks["max_dead_end_m"]["status"] == "not_applicable"


def bound_bridge(monkeypatch, tmp_path, *, units="Millimeters"):
    document = str(tmp_path / "Exit trial.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", document)

    def respond(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"object_observation": 4}})
        assert request["type"] == "get_rhino_objects" and request["expected_model_path"] == document
        assert request["scope"] == "document"
        if MISSING in request["object_ids"]:
            return json.dumps({"status": "error", "error_code": "invalid_arguments",
                               "message": f"IDs are not top-level model objects: {MISSING}"})
        return json.dumps({"status": "success", "document_units": units,
                           "objects": [{"id": guid, "bounds": {"center": [0, 0, 0]}}
                                       for guid in request["object_ids"]]})

    return respond


def measured(x, y, z, *, width=900, **details):
    return {"x_mm": x, "y_mm": y, "z_mm": z, "width_mm": width, **details}


def test_invalid_exit_guid_evidence(call_tool, monkeypatch, tmp_path):
    server = egress_server(bound_bridge(monkeypatch, tmp_path))
    correct = measured(0, 0, 0, object_id=FIRST)
    outside = measured(24000, 20000, 0, object_id=SECOND)
    upper = measured(0, 0, 4000, object_id=THIRD)
    no_measurement = {"object_id": FOURTH, "width_mm": 900}
    missing = measured(0, 24000, 0, object_id=MISSING)
    same_object = measured(30000, 0, 0, object_id=FIRST)
    result, evidence = call_tool(server, EGRESS, plate_polygon_mm=FOOTPRINT,
                                 plate_bounds_mm=BOUNDS, **FLOOR,
                                 exits=[correct, outside, upper, no_measurement, missing, same_object])
    assert result.is_error and evidence["status"] == "error"
    assert evidence["footprint_source"] == "polygon" and evidence["gross_area_m2"] == 576
    assert [(item["index"], item["object_id"], item["reason_code"]) for item in evidence["invalid_exits"]] == [
        (1, SECOND, "outside_footprint"), (2, THIRD, "different_floor"),
        (3, FOURTH, "threshold_unconfirmed"), (4, MISSING, "object_unavailable"),
        (5, FIRST, "duplicate_exit"),
    ]
    assert all(item["reason"] for item in evidence["invalid_exits"])
    assert evidence["invalid_exits"][1]["z_mm"] == 4000
    assert "x_mm" not in evidence["invalid_exits"][2]
    assert "checks" not in evidence and "passed" not in evidence


@pytest.mark.parametrize(("x", "z", "reason"), [
    (30000, 0, None), (30001, 1, None), (30000.9, 0.9, None),
    (30001.1, 0, "outside_footprint"), (30000, 1.1, "different_floor"),
])
def test_floor_tolerance_mm(call_tool, x, z, reason):
    result, evidence = call_tool(egress_server(), EGRESS, plate_polygon_mm=FOOTPRINT,
                                 **FLOOR, exits=[measured(0, 0, 0), measured(x, 0, z)],
                                 travel_distances_m=[15], no_dead_end=True)
    assert evidence["xy_tolerance_mm"] == evidence["z_tolerance_mm"] == 1
    if reason is None:
        assert not result.is_error and evidence["passed"] is True and evidence["review_status"] == "pass"
    else:
        assert result.is_error and evidence["invalid_exits"][0]["reason_code"] == reason


@pytest.mark.parametrize(("x", "y", "duplicate"), [
    (0, 0, True), (0.5, 0, True), (1, 0, True), (0.8, 0.8, False), (30000, 0, False),
])
def test_duplicate_exit_distance(call_tool, x, y, duplicate):
    result, evidence = call_tool(egress_server(), EGRESS, plate_polygon_mm=FOOTPRINT, **FLOOR,
                                 exits=[measured(0, 0, 0), measured(x, y, 0)],
                                 travel_distances_m=[15], no_dead_end=True)
    if duplicate:
        assert result.is_error and evidence["error_code"] == "invalid_exits"
        [invalid] = evidence["invalid_exits"]
        assert invalid["index"] == 1 and invalid["reason_code"] == "duplicate_exit"
        assert "checks" not in evidence
    else:
        checks = {item["check"]: item for item in evidence["checks"]}
        assert not result.is_error and checks["exit_count"]["provided"] == 2
        if x == 30000:
            assert evidence["passed"] is True


def test_thresholds_from_inch_document(call_tool, monkeypatch, tmp_path):
    server = egress_server(bound_bridge(monkeypatch, tmp_path, units="Inches"))
    mm_per_inch = 25.4
    width, depth, elevation = (value * mm_per_inch for value in (1200, 1000, 144))
    result, evidence = call_tool(server, EGRESS, plate_bounds_mm=[0, 0, width, depth],
                                 floor_name="2F", floor_elevation_mm=elevation,
                                 exits=[measured(0, 0, elevation, object_id=FIRST),
                                        measured(width, depth, elevation, object_id=SECOND)],
                                 travel_distances_m=[15], no_dead_end=True)
    assert not result.is_error and evidence["review_status"] == "pass"
    assert evidence["floor_elevation_mm"] == 3657.6
    assert evidence["gross_area_m2"] == 774.2


@pytest.mark.parametrize("polygon", [False, True], ids=["bounds", "polygon"])
def test_net_area_at_footprint_precision(call_tool, polygon):
    side = 10000.3
    footprint = ({"plate_polygon_mm": [[0, 0], [side, 0], [side, side], [0, side]]}
                 if polygon else {"plate_bounds_mm": [0, 0, side, side]})
    options = dict(**footprint, exits=[measured(0, 0, 0), measured(side, side, 0)])
    server = egress_server()
    for net_area in (100.00600008, 100.00600009):
        result, evidence = call_tool(server, EGRESS, **options, net_area_m2=net_area)
        assert not result.is_error, evidence
        assert evidence["occupant_load"] == 11
    result, evidence = call_tool(server, EGRESS, **options, net_area_m2=100.00600010)
    assert result.is_error and evidence["error_code"] == "net_area_exceeds_footprint"


def test_net_area_uses_concave_outline(call_tool):
    options = dict(plate_polygon_mm=FOOTPRINT, **FLOOR,
                   exits=[measured(0, 0, 0), measured(30000, 0, 0)])
    result, evidence = call_tool(egress_server(), EGRESS, **options, net_area_m2=650)
    assert result.is_error and evidence["error_code"] == "net_area_exceeds_footprint"
    assert evidence["gross_area_m2"] == 576 and "invalid_exits" not in evidence

    result, evidence = call_tool(egress_server(), EGRESS, **options, net_area_m2=500)
    assert not result.is_error and evidence["area_m2"] == 500 and evidence["occupant_load"] == 54


@pytest.mark.parametrize(("width", "lengths", "dead_end", "summary", "travel", "corridor"), [
    (900, [], 0, "partial_pass", "unreviewed", "unreviewed"),
    (800, [], 0, "fail", "unreviewed", "unreviewed"),
    (900, [15], 8, "pass", "pass", "pass"),
    (900, [15], 16, "fail", "pass", "fail"),
])
def test_review_coverage(call_tool, width, lengths, dead_end, summary, travel, corridor):
    result, evidence = call_tool(egress_server(), EGRESS, plate_polygon_mm=FOOTPRINT, **FLOOR,
                                 exits=[measured(0, 0, 0), measured(30000, 0, 0, width=width)],
                                 travel_distances_m=lengths, dead_end_m=dead_end)
    assert not result.is_error and evidence["status"] == "executed"
    assert evidence["review_status"] == summary and evidence["passed"] is (summary == "pass")
    checks = {item["check"]: item for item in evidence["checks"]}
    assert checks["max_travel_distance_m"]["status"] == travel
    assert checks["max_dead_end_m"]["status"] == corridor
    assert all(item["reason"] for item in checks.values())


def test_conflicting_corridor_evidence(call_tool):
    result, evidence = call_tool(egress_server(), EGRESS, plate_bounds_mm=BOUNDS, **FLOOR,
                                 exits=[measured(0, 0, 0)], dead_end_m=7, no_dead_end=True)
    assert result.is_error and evidence["error_code"] == "invalid_arguments"
    assert "no_dead_end" in evidence["message"] and "review_status" not in evidence
