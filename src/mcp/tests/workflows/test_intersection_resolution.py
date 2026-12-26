import base64
import io
import json
import sqlite3
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastmcp import FastMCP
from PIL import Image

from rhinobeyond.intersect import tools
from rhinobeyond.intersect.workflow import Workflow
from rhinobeyond.retrieval_store import RhinoBeyondStore


def guid(number):
    return str(UUID(int=number))


CUTTER = {"object_id": guid(1), "path": [guid(3), guid(4)]}
TARGET = {"object_id": guid(2), "path": []}
OTHER_INSTANCE = {"object_id": guid(5), "path": CUTTER["path"]}
BEFORE = "1" * 64
AFTER = "2" * 64


@pytest.mark.parametrize("recheck", ["null", "other_occurrence", "other_instance", "changed", "zero", "missing",
                                     "old_target_geometry", "positive", "next_review_failed", "next_capture_failed"])
def test_block_cutter_recheck(tmp_path, monkeypatch, recheck):
    model = tmp_path / "Atrium.3dm"
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(model))
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_ARTIFACT_DIR", "design")
    raster = io.BytesIO()
    Image.new("RGB", (1280, 504)).save(raster, format="PNG")
    picture = {"data": base64.b64encode(raster.getvalue()).decode(), "mime_type": "image/png",
               "width": 1280, "height": 504}
    cut = []
    confirmations = []
    receipt = {"edited": True, "keep_id": CUTTER["object_id"], "trim_id": TARGET["object_id"],
               "previous_geometry_crc": 21, "geometry_crc": 22}
    positive = recheck in ("positive", "next_review_failed", "next_capture_failed")
    next_overlap = {"status": "positive_volume", "volume_model_units3": 8}

    def pair_row(candidate, state, overlap):
        a, b = (TARGET, candidate) if cut else (candidate, TARGET)
        crc = 22 if cut and recheck != "old_target_geometry" else 21
        return {"a": {"handle": a, "geometry_crc": crc if a == TARGET else 7},
                "b": {"handle": b, "geometry_crc": crc if b == TARGET else 7},
                "pair_state": state, "overlap": overlap}

    def bridge(raw):
        request = json.loads(raw)
        match request["type"]:
            case "get_rhino_context":
                return json.dumps({"status": "success", "capabilities": {"intersection_review": 3}})
            case "intersection_review":
                if cut and recheck == "next_review_failed":
                    return json.dumps({"status": "error", "error_code": "invalid_intersection_comparison"})
                image = {**picture, "data": "not a PNG"} if cut and recheck == "next_capture_failed" else picture
                first, second = (TARGET, OTHER_INSTANCE) if cut else (CUTTER, TARGET)
                return json.dumps({"status": "success", "image": image, "pair_state": BEFORE, "pair_kind": "overlap",
                                   "objects": [{"number": 1, "handle": first}, {"number": 2, "handle": second}],
                                   "overlap": next_overlap})
            case "intersection_resolve":
                cut.append(request)
                candidate = CUTTER
                state = AFTER
                overlap = {"status": "unknown", "reason": "BooleanIntersection returned null.",
                           "failure_code": "boolean_intersection_null"}
                if recheck == "other_occurrence":
                    candidate = {"object_id": CUTTER["object_id"], "path": [guid(3), guid(6)]}
                elif recheck == "other_instance":
                    candidate = OTHER_INSTANCE
                elif recheck == "changed":
                    state = "3" * 64
                elif recheck == "zero":
                    overlap = {"status": "zero_volume", "volume_model_units3": 0}
                elif positive:
                    overlap = {"status": "positive_volume", "volume_model_units3": 0.25,
                               "method": "boolean_intersection", "boolean_intersection_performed": True}
                # Reported operand order can reverse after replacement.
                pair = pair_row(candidate, state, overlap)
                confirmations.append(pair)
                if recheck == "missing":
                    return json.dumps({"status": "success", "result": receipt})
                return json.dumps({"status": "success", "result": {**receipt, "recheck_pair_state": AFTER},
                                   "recheck": pair})
            case "get_object_intersections":
                if cut and recheck != "zero" and not positive:
                    pytest.fail("The missing or failed exact recheck must be reported before a new scope scan.")
                pair = confirmations[0] if cut else pair_row(CUTTER, BEFORE, {"status": "positive_volume"})
                if cut and positive:
                    pair = pair_row(OTHER_INSTANCE, BEFORE, next_overlap)
                return json.dumps({"status": "success", "scope_state": "scope", "offset": 0,
                                   "pairs": [{**pair, "pair_index": 0}], "unsupported_objects": [],
                                   "pagination_complete": True})
        pytest.fail(f"Unexpected native operation: {request}")

    # Exercise the workflow before the separately owned public schema projection.
    workflow = Workflow(bridge, lambda: pytest.fail("A cut does not use the retrieval store."))
    review = workflow.execute(ids=[CUTTER["object_id"], TARGET["object_id"], OTHER_INSTANCE["object_id"]],
                              include_block=True)
    assert not review.is_error
    review_id = review.structured_content["review_id"]

    rejected = workflow.execute(review_id=review_id, choice=1)
    assert rejected.is_error and rejected.structured_content["error_code"] == "unsupported_block_subtraction"
    assert not cut

    output = workflow.execute(review_id=review_id, choice=2)
    evidence = output.structured_content
    attempt, = cut
    assert attempt["expected_model_path"] == str(model)
    assert attempt["keep"] == CUTTER and attempt["trim"] == TARGET and attempt["pair_state"] == BEFORE
    assert evidence["previous_result"]["status"] == "resolved"
    for key in ("edited", "keep_id", "trim_id", "geometry_crc"):
        assert evidence["previous_result"][key] == receipt[key]
    assert "next_step_guide" not in evidence
    if recheck == "zero" or positive:
        assert evidence["previous_result"]["recheck"] == {
            "a": {"handle": TARGET, "geometry_crc": 22},
            "b": {"handle": CUTTER, "geometry_crc": 7},
            "overlap": {"status": "positive_volume", "volume_model_units3": 0.25, "method": "boolean_intersection"}
            if positive else {"status": "zero_volume", "volume_model_units3": 0},
        }
        if recheck == "zero":
            assert not output.is_error and evidence["state"] == "completed"
        elif recheck == "positive":
            assert not output.is_error and evidence["state"] == "awaiting_choice"
            assert evidence["overlap"] == next_overlap
            assert [row["handle"] for row in evidence["objects"]] == [TARGET, OTHER_INSTANCE]
        else:
            expected_error = ("invalid_intersection_comparison" if recheck == "next_review_failed"
                              else "invalid_intersection_image")
            assert output.is_error and evidence["error_code"] == expected_error
    elif recheck == "null":
        assert output.is_error and evidence["failed_pairs"] == confirmations
        assert evidence["error_code"] == "intersection_recheck_failed"
    else:
        assert output.is_error and evidence["failed_pairs"] is None
        assert evidence["error_code"] == "intersection_recheck_unconfirmed"
        assert evidence["requires_reconciliation"]
    if recheck != "zero" and not positive:
        assert "recheck" not in evidence["previous_result"]
    repeated = workflow.execute(review_id=review_id, choice=2)
    assert repeated.is_error and len(cut) == 1


@pytest.mark.parametrize("defect", ["legacy_bridge", "missing_query_state", "missing_comparison_state"])
def test_unbound_comparison_cannot_authorize_cut(tmp_path, monkeypatch, call_tool, defect):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    calls = []

    def bridge(raw):
        operation = json.loads(raw)["type"]
        calls.append(operation)
        match operation:
            case "get_rhino_context":
                version = 2 if defect == "legacy_bridge" else 3
                return json.dumps({"status": "success", "capabilities": {"intersection_review": version}})
            case "get_object_intersections":
                pair = {"a": {"handle": CUTTER}, "b": {"handle": TARGET}, "overlap": {"status": "positive_volume"}}
                if defect != "missing_query_state":
                    pair["pair_state"] = BEFORE
                return json.dumps({"status": "success", "scope_state": "scope", "offset": 0,
                                   "pairs": [{**pair, "pair_index": 0}], "unsupported_objects": [],
                                   "pagination_complete": True})
            case "intersection_review":
                raster = io.BytesIO()
                Image.new("RGB", (1280, 504)).save(raster, format="PNG")
                picture = {"data": base64.b64encode(raster.getvalue()).decode(), "mime_type": "image/png",
                           "width": 1280, "height": 504}
                return json.dumps({"status": "success", "image": picture, "pair_kind": "overlap",
                                   "objects": [{"number": 1, "handle": CUTTER}, {"number": 2, "handle": TARGET}]})
        pytest.fail(f"Unexpected native operation: {operation}")

    server = FastMCP("Intersection resolution")
    tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    reply, evidence = call_tool(server, "intersect_02-resolve",
                                object_ids=[CUTTER["object_id"], TARGET["object_id"]], include_block=True)

    assert reply.is_error and "review_id" not in evidence
    assert "intersection_resolve" not in calls
    if defect == "legacy_bridge":
        assert calls == ["get_rhino_context"]
        assert "intersection_review>=3" in evidence["message"]
    elif defect == "missing_query_state":
        assert "intersection_review" not in calls
        assert evidence["failed_pairs"][0]["overlap"]["status"] == "positive_volume"
    else:
        assert evidence["error_code"] == "invalid_intersection_comparison"


@pytest.mark.parametrize("positive_first", [False, True])
def test_review_continues_past_unassessed_pair(tmp_path, monkeypatch, call_tool, positive_first):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_ARTIFACT_DIR", "design")
    raster = io.BytesIO()
    Image.new("RGB", (1280, 504)).save(raster, format="PNG")
    picture = {"data": base64.b64encode(raster.getvalue()).decode(), "mime_type": "image/png",
               "width": 1280, "height": 504}
    surveyed = [{"a": {"handle": TARGET}, "b": {"handle": OTHER_INSTANCE}, "overlap": {"status": "unknown"}},
                {"a": {"handle": CUTTER}, "b": {"handle": TARGET}, "pair_state": BEFORE,
                 "overlap": {"status": "positive_volume"}}]
    if positive_first:
        surveyed.reverse()

    def bridge(raw):
        request = json.loads(raw)
        match request["type"]:
            case "get_rhino_context":
                return json.dumps({"status": "success", "capabilities": {"intersection_review": 3}})
            case "get_object_intersections":
                position = 1 if request["cursor"] else 0
                done = position == 1
                return json.dumps({"status": "success", "pairs": [{**surveyed[position], "pair_index": position}],
                                   "unsupported_objects": [], "offset": position, "scope_state": "scope",
                                   "pagination_complete": done, "next_cursor": None if done else "page-2"})
            case "intersection_review":
                return json.dumps({"status": "success", "image": picture, "pair_state": BEFORE, "pair_kind": "overlap",
                                   "objects": [{"number": 1, "handle": CUTTER}, {"number": 2, "handle": TARGET}]})
        pytest.fail(f"Unexpected native operation: {request}")

    server = FastMCP("Intersection resolution")
    tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    reply, comparison = call_tool(server, "intersect_02-resolve",
                                  object_ids=[CUTTER["object_id"], TARGET["object_id"], OTHER_INSTANCE["object_id"]],
                                  include_block=True)
    assert not reply.is_error and comparison["state"] == "awaiting_choice"
    reply, complete = call_tool(server, "intersect_02-resolve", review_id=comparison["review_id"], choice="skip")
    assert not reply.is_error and complete["state"] == "completed"
    assert complete["assessment"] == "incomplete" and complete["unassessed_pairs"] == 1
    assert complete["skipped_pairs"] == 1
    assert "recheck" not in complete["previous_result"]


@pytest.mark.parametrize("choice", [0, 1])
@pytest.mark.parametrize("protected", ["none", "scene", "holon", "both", "changed_metadata",
                                       "new_target_scene", "new_peer_scene", "unchanged_peer_scene", "next_refs_failed",
                                       "unknown_target", "unknown_peer", "unconfirmed_metadata", "legacy_bridge"])
def test_duplicate_choice(tmp_path, monkeypatch, call_tool, choice, protected):
    model = str(tmp_path / "Rails.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model)
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_ARTIFACT_DIR", "design")
    store = RhinoBeyondStore(tmp_path / "state.sqlite3")
    ids = [guid(10), guid(11)]
    handles = [{"object_id": identity, "path": []} for identity in ids]
    target, keep = ids[choice], ids[1 - choice]
    unknown_id = guid(14)
    unknown_object = {"object_id": unknown_id, "path": []}
    if protected in ("unknown_target", "unknown_peer"):
        ids.append(unknown_id)
    if protected == "next_refs_failed":
        next_id = guid(13)
        next_object = {"object_id": next_id, "path": []}
        ids.append(next_id)
        duplicate_refs = store.duplicate_refs

        def fail_next_lookup(path, roots, operation):
            if operation == "review" and next_object["object_id"] in roots:
                raise sqlite3.OperationalError("database is locked")
            return duplicate_refs(path, roots, operation)

        monkeypatch.setattr(store, "duplicate_refs", fail_next_lookup)
    objects = set(ids)
    scene = store.create_scene("Deck")
    includes_scene = protected in ("scene", "both", "new_target_scene")
    includes_holon = protected in ("holon", "both")

    def native_objects(_, requested):
        return {key: {"rhino_guid": key} for key in requested if key in objects}, set(requested) - objects

    if includes_scene and protected != "new_target_scene":
        store.change_scene_objects(scene["scene_id"], model, [target], True, pytest.fail, native_objects)
    if protected == "unchanged_peer_scene":
        store.change_scene_objects(scene["scene_id"], model, [keep], True, pytest.fail, native_objects)
    holon = {"holon_id": "holon_rail", "name": "Rail"}
    if includes_holon:
        def register_holon(request):
            return {"status": "success", "component": {**request, "model_path": request["expected_model_path"],
                        "scene_ids": [], "complete": True,
                        "objects": [{"rhino_guid": target, "component_id": holon["holon_id"],
                                     "object_type": "Brep", "bounds_mm": [0, 0, 0, 10, 10, 10]}]}}
        # A registered Holon protects its direct members even without a Scene link.
        store.upsert_component(model_path=model, name=holon["name"], object_ids=[target],
                               component_id=holon["holon_id"], rhino_group_id=guid(12), native_apply=register_holon)
    raster = io.BytesIO()
    Image.new("RGB", (1280, 504)).save(raster, format="PNG")
    picture = {"data": base64.b64encode(raster.getvalue()).decode(), "mime_type": "image/png",
               "width": 1280, "height": 504}
    native_removals = []

    def bridge(raw):
        request = json.loads(raw)
        match request["type"]:
            case "get_rhino_context":
                capabilities = {"intersection_review": 3}
                if protected != "legacy_bridge":
                    capabilities["intersection_duplicate_metadata"] = 1
                return json.dumps({"status": "success", "capabilities": capabilities})
            case "get_object_intersections":
                assert set(request["object_ids"]) == objects
                first, second = handles
                if protected == "next_refs_failed" and native_removals:
                    first, second = handles[1 - choice], next_object
                duplicate = {"a": {"handle": first}, "b": {"handle": second},
                             "overlap": {"status": "identical_geometry"}, "pair_state": BEFORE}
                pairs: list[dict[str, Any]] = [duplicate] if len(objects) >= 2 else []
                if protected in ("unknown_target", "unknown_peer"):
                    unknown = handles[choice if protected == "unknown_target" else 1 - choice]
                    evidence = {"a": {"handle": unknown}, "b": {"handle": unknown_object},
                                "overlap": {"status": "unknown"}}
                    if not native_removals:
                        pairs.insert(0, evidence)
                    elif protected == "unknown_peer":
                        pairs = [evidence]
                    else:
                        pairs = [{**evidence, "a": {"handle": handles[1 - choice]},
                                  "overlap": {"status": "zero_volume"}}]
                return json.dumps({"status": "success", "pairs": [{**pair, "pair_index": index}
                                                                    for index, pair in enumerate(pairs)],
                                   "unsupported_objects": [], "offset": 0, "scope_state": "scope",
                                   "pagination_complete": True})
            case "intersection_review":
                scenes = request["scene_references"]
                expected = {target: includes_scene and protected != "new_target_scene",
                            keep: protected == "unchanged_peer_scene"}
                assert {identity: bool(refs) for identity, refs in scenes.items()} == expected
                return json.dumps({"status": "success", "image": picture, "pair_state": BEFORE, "pair_kind": "duplicate",
                                   "duplicate_state": None if protected == "unconfirmed_metadata" else AFTER,
                                   "objects": [{"number": i, "handle": entry} for i, entry in enumerate(handles)]})
            case "intersection_resolve":
                native_removals.append(request)
                assert request["operation"] == "remove_duplicate" and request["pair_state"] == BEFORE
                assert request["duplicate_state"] == AFTER
                assert request["trim"]["object_id"] == target and request["keep"]["object_id"] == keep
                scenes = request["scene_references"]
                expected = {target: includes_scene, keep: protected in ("new_peer_scene", "unchanged_peer_scene")}
                assert {identity: [ref["scene_id"] for ref in refs] for identity, refs in scenes.items()} == {
                    identity: [scene["scene_id"]] if expected_ref else [] for identity, expected_ref in expected.items()
                }
                assert [ref["component_id"] for ref in request["registrations"]] == ([holon["holon_id"]] if includes_holon else [])
                if includes_scene or includes_holon:
                    return json.dumps({"status": "error", "error_code": "duplicate_referenced", "mutation_state": "not_started",
                                       "direct_references": {"scenes": scenes[target], "holons": [holon] if includes_holon else []}})
                if protected in ("changed_metadata", "new_peer_scene"):
                    return json.dumps({"status": "error", "error_code": "stale_duplicate_metadata", "mutation_state": "not_started"})
                objects.remove(target)
                return json.dumps({"status": "success", "result": {"edited": True, "removed_id": target,
                                                                     "keep_id": keep}})
        pytest.fail(f"Unexpected native operation: {request}")

    server = FastMCP("Duplicate removal")
    tools.register(server, SimpleNamespace(_send_and_receive=bridge, retrieval_store=store))
    reply, comparison = call_tool(server, "intersect_02-resolve", object_ids=ids)
    assert not reply.is_error and comparison["pair_kind"] == "duplicate"
    assert [row["number"] for row in comparison["objects"]] == [0, 1] and not native_removals
    review_id = comparison["review_id"]
    if protected in ("new_target_scene", "new_peer_scene"):
        object_id = target if protected == "new_target_scene" else keep
        store.change_scene_objects(scene["scene_id"], model, [object_id], True, pytest.fail, native_objects)
    reply, evidence = call_tool(server, "intersect_02-resolve", review_id=review_id, choice=choice)
    if protected in ("unconfirmed_metadata", "legacy_bridge"):
        expected = "stale_duplicate_metadata" if protected == "unconfirmed_metadata" else "unsupported_intersection_review"
        assert reply.is_error and evidence["error_code"] == expected
        assert not native_removals and objects == set(ids)
        reply, evidence = call_tool(server, "intersect_02-resolve", review_id=review_id, choice="skip")
        assert not reply.is_error and evidence["previous_result"]["status"] == "skipped"
        assert not native_removals and objects == set(ids)
        return
    if includes_scene or includes_holon:
        assert reply.is_error and evidence["error_code"] == "duplicate_referenced"
        assert objects == set(ids)
        assert bool(evidence["direct_references"]["scenes"]) == includes_scene
        assert bool(evidence["direct_references"]["holons"]) == includes_holon
        assert store.get_scene(scene["scene_id"])["direct_objects"] == int(includes_scene)
        if includes_holon:
            assert store.get_component(holon["holon_id"])["rhino_group_id"] == guid(12)
        reply, evidence = call_tool(server, "intersect_02-resolve", review_id=review_id, choice="skip")
        assert not reply.is_error and evidence["state"] == "completed"
        assert objects == set(ids)
    elif protected in ("changed_metadata", "new_peer_scene"):
        assert reply.is_error and evidence["error_code"] == "stale_duplicate_metadata"
        assert objects == set(ids)
    elif protected == "next_refs_failed":
        assert reply.is_error and evidence["error_code"] == "duplicate_references_unconfirmed"
        assert evidence["previous_result"]["status"] == "removed"
        assert evidence["previous_result"]["removed_id"] == target
        assert objects == {keep, next_object["object_id"]}
    elif protected in ("unknown_target", "unknown_peer"):
        assert not reply.is_error and evidence["state"] == "completed"
        assert evidence["previous_result"]["status"] == "removed"
        assert objects == {keep, unknown_id}
        if protected == "unknown_target":
            assert "assessment" not in evidence and "unassessed_pairs" not in evidence
        else:
            assert evidence["assessment"] == "incomplete" and evidence["unassessed_pairs"] == 1
    else:
        assert not reply.is_error and evidence["state"] == "completed"
        assert evidence["previous_result"]["status"] == "removed"
        assert "recheck" not in evidence["previous_result"]
        assert objects == {keep}
    repeated, _ = call_tool(server, "intersect_02-resolve", review_id=review_id, choice=choice)
    assert repeated.is_error and len(native_removals) == 1
