import json
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastmcp import FastMCP

from rhinobeyond.intersect import tools as intersect_tools
from rhinobeyond.inspect import object_inputs, object_queries, tools


MATCH = str(UUID(int=1))
TEXT_KEYS = [{"key": "construction_reference"}, {"key": "construction_detail"}]
FLOOR = {"source": "attributes", "key": "Floor"}
FLOOR_EMPTY = {**FLOOR, "any_of": [""]}


@pytest.mark.parametrize("filters,version,error", [
    ({"user_text": {"include": TEXT_KEYS, "include_mode": "all", "exclude": [{"key": "skip"}]}}, 9, None),
    ({"user_dictionary": {"include": [FLOOR], "exclude": [{**FLOOR, "source": "geometry"}, {"source": "geometry", "key": "Marker"}],
                          "exclude_mode": "any"}}, 9, None),
    ({"user_dictionary": {"include": [FLOOR_EMPTY]}}, 7, None),
    ({"user_text": [{"key": "construction_detail", "any_of": ["brick"]}]}, 5, None),
    *[({"user_text": [{"key": "construction_detail", "value_state": state}]}, 10, None)
      for state in ("missing", "blank", "populated")],
    ({"user_text": {"include": [{"key": "construction_detail", "value_state": "populated"}]}},
     9, "unsupported_object_observation"),
    ({"group": {"include": ["A", "B"], "include_mode": "all"}}, 8, None),
    ({"user_text": {"include": [{"key": "construction_detail"}], "include_mode": "all"}}, 9, None),
    ({"user_dictionary": {"exclude": [FLOOR], "exclude_mode": "any"}}, 9, None),
    ({"group": {"include": ["A"], "include_mode": "all", "exclude": ["B"], "exclude_mode": "any"}}, 9, None),
    ({"user_text": {"include": TEXT_KEYS}}, 9, "invalid_arguments"),
    ({"user_dictionary": {"exclude": [FLOOR_EMPTY, FLOOR], "exclude_mode": "all"}}, 9, "invalid_arguments"),
    ({"user_text": {"exclude": [TEXT_KEYS[0]]}}, 8, "unsupported_object_observation"),
])
def test_metadata_query_arguments(tmp_path, monkeypatch, call_tool, filters, version, error):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Walls.3dm"))
    requests = []

    def bridge(raw):
        request = json.loads(raw)
        requests.append(request)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"object_observation": version}})
        assert request["filters"] == filters
        return json.dumps({"status": "success", "objects": [{"id": MATCH}]})

    server = FastMCP("Metadata query")
    tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    result, evidence = call_tool(server, "inspect_02-get_objects", filters=filters, include_ids=True)
    if error:
        assert result.is_error and evidence["error_code"] == error
        expected = [] if error == "invalid_arguments" else ["get_rhino_context"]
        assert [request["type"] for request in requests] == expected
    else:
        assert not result.is_error
        assert evidence["objects"] == [{"id": MATCH}]


def test_document_group_query_guides_public_arguments(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Walls.3dm"))
    group = str(UUID(int=2))

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"object_observation": 9}})
        assert request["scope"] == "document"
        assert request["group_ids"] == [group]
        return json.dumps({
            "status": "success",
            "objects": [{"id": MATCH}],
            "limitations": [
                "Top-level model objects only. scope=groups uses the distinct model-space members of the requested "
                "groups; other group relations do not expand the set. Block contents require result_mode=hierarchy.",
                "Filters describe metadata.",
            ],
        })

    server = FastMCP("Group query")
    tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    result, evidence = call_tool(server, "inspect_02-get_objects", scope="document", group_ids=[group],
                                 include_ids=True)

    assert not result.is_error
    assert evidence["objects"] == [{"id": MATCH}]
    group_hint, metadata_hint = evidence["limitations"]
    assert "scope=document" in group_hint and "group_ids" in group_hint
    assert "result_mode=hierarchy" in group_hint
    assert metadata_hint == "Filters describe metadata."


def test_intersection_review_preserves_legacy_metadata(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Walls.3dm"))
    ids = [MATCH, str(UUID(int=2))]
    text = [{"key": "construction_detail", "any_of": ["brick"]}]
    dictionary = {"include": [FLOOR_EMPTY]}
    review_requests = []
    pair_state = "a1" * 32

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {
                "intersection_review": 3, "intersection_user_text": 1, "intersection_user_dictionary": 1}})
        if request["type"] == "get_object_intersections":
            return json.dumps({"status": "success", "pagination_complete": True, "unsupported_objects": [],
                               "scope_state": "scope", "offset": 0,
                               "pairs": [{"pair_index": 0, "a": {"handle": {"object_id": ids[0]}},
                                          "b": {"handle": {"object_id": ids[1]}},
                                          "overlap": {"status": "positive_volume"},
                                          "pair_state": pair_state}]})
        assert request["type"] == "intersection_review"
        review_requests.append(request)
        return json.dumps({"status": "success", "filtered_out": True})

    server = FastMCP("Metadata review")
    intersect_tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    result, evidence = call_tool(server, "intersect_02-resolve", object_ids=ids,
                                 user_text=text, user_dictionary=dictionary)
    assert not result.is_error and evidence["state"] == "completed"
    (request,) = review_requests
    assert request["pair_state"] == pair_state
    assert (request["a"]["object_id"], request["b"]["object_id"]) == tuple(ids)
    assert request["user_text"] == text and request["user_dictionary"] == dictionary


def test_validate_filters_shorthand_and_schema(tmp_path, monkeypatch):
    from jsonschema import Draft202012Validator

    schema_validator = Draft202012Validator(object_inputs.FILTERS.json_schema())
    for key in ("layer", "name", "object_type", "block", "material"):
        assert schema_validator.is_valid({key: "Feedback"})
        assert schema_validator.is_valid({key: ["Feedback", "M::wall"]})
        assert schema_validator.is_valid({key: {"include": ["Feedback"]}})
        assert not schema_validator.is_valid({key: ""})
        assert not schema_validator.is_valid({key: []})
        assert not schema_validator.is_valid({key: 123})
    assert schema_validator.is_valid({"group": {"include": ["A"], "include_mode": "all", "exclude": ["B"], "exclude_mode": "any"}})
    assert schema_validator.is_valid({"user_text": {"include": [{"key": "k"}], "include_mode": "all"}})
    assert schema_validator.is_valid({"user_dictionary": {"exclude": [FLOOR], "exclude_mode": "any"}})

    caller_input = {"layer": "Feedback", "name": ["Wall", "Slab"], "material": {"include": ["Concrete"], "exclude": ["Old"]}}
    snapshot = dict(caller_input)
    normalized = object_queries.validate_filters(caller_input)
    assert caller_input == snapshot
    assert normalized == {
        "layer": {"include": ["Feedback"]},
        "name": {"include": ["Wall", "Slab"]},
        "material": {"include": ["Concrete"], "exclude": ["Old"]},
    }

    for field in ("layer", "name", "object_type", "block", "material"):
        assert object_queries.validate_filters({field: "Feedback"}) == {field: {"include": ["Feedback"]}}
        assert object_queries.validate_filters({field: ["Feedback", "M::wall"]}) == {
            field: {"include": ["Feedback", "M::wall"]}
        }
        assert object_queries.validate_filters({field: {"include": ["Feedback"]}}) == {
            field: {"include": ["Feedback"]}
        }
        for bad in ("", [], 123, ["Feedback", ""]):
            with pytest.raises(ValueError):
                object_queries.validate_filters({field: bad})
    assert object_queries.validate_filters({"group": {"include": ["A"], "include_mode": "all"}}) == {
        "group": {"include": ["A"], "include_mode": "all"}
    }
    assert object_queries.validate_filters({"user_text": {"exclude": [{"key": "k"}], "exclude_mode": "any"}}) == {
        "user_text": {"exclude": [{"key": "k"}], "exclude_mode": "any"}
    }

    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Walls.3dm"))
    dispatched = []

    def bridge(raw):
        request = json.loads(raw)
        dispatched.append(request)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"object_observation": 7}})
        return json.dumps({"status": "success", "objects": [{"id": MATCH}]})

    ok_raw = object_queries.query(
        bridge,
        scope="current",
        ids=None,
        filters={"layer": "Feedback", "object_type": ["Brep", "Extrusion"]},
        include_geometry=False,
        offset=0,
        limit=50,
        expected_model_path="",
    )
    ok_body = json.loads(ok_raw)
    assert ok_body["status"] == "success"
    assert dispatched[-1]["filters"] == {
        "layer": {"include": ["Feedback"]},
        "object_type": {"include": ["Brep", "Extrusion"]},
    }

    bad_result = object_queries.query(
        bridge,
        scope="current",
        ids=None,
        filters={"layer": ""},
        include_geometry=False,
        offset=0,
        limit=50,
        expected_model_path="",
    )
    assert bad_result.is_error
    assert bad_result.structured_content["error_code"] == "invalid_arguments"
