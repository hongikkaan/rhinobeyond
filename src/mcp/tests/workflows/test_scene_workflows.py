import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastmcp import FastMCP
from rhinobeyond.store_common import ComponentReconciliationError
from rhinobeyond.retrieval_store import RhinoBeyondStore
from rhinobeyond.scene.tools import register


@pytest.mark.parametrize('group_count,size,fault', [
    (64, 1000, None), (1, 55000, None), (1, 55000, 'short'),
    (1, 55000, 'wrong_document'), (1, 55000, 'changed_members'),
])
def test_large_scene_group_observation(tmp_path, monkeypatch, call_tool, group_count, size, fault):
    model = str(tmp_path / 'Hall.3dm')
    monkeypatch.setenv('RHINOBEYOND_MODEL_PATH', model)
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    scene = store.create_scene('Hall')['scene_id']
    groups = [str(UUID(int=i + 1)) for i in range(group_count)]
    catalog = {key: [str(UUID(int=1000 + i * size + j)) for j in range(size)] for i, key in enumerate(groups)}
    digests = {key: sha256(''.join(ids).encode('ascii')).hexdigest() for key, ids in catalog.items()}
    pages = []

    def send(payload):
        request = json.loads(payload)
        if request['type'] == 'get_rhino_context':
            return json.dumps(dict(status='success', capabilities=dict(design_components=1,
                component_registry=2, scene_groups=1, object_observation=2)))
        if request['type'] == 'get_rhino_objects':
            return json.dumps(dict(status='success', model_path=model, editing={'stable': True}, complete=True,
                                   objects=[dict(id=key, object_type='Brep') for key in request['object_ids']]))
        assert request['action'] == 'inspect_scene_groups'
        offset, limit = request.get('member_offset', 0), request.get('member_limit', size)
        rows = {key: dict(kind='ordinary', member_ids=catalog[key][offset:offset + limit],
                          member_count=size, membership_digest=digests[key]) for key in request['group_ids']}
        if offset and fault == 'short':
            rows[groups[0]]['member_ids'].pop()
        if offset and fault == 'changed_members':
            rows[groups[0]]['member_ids'][0] = str(UUID(int=999))
        result = json.dumps(dict(status='success', model_path=model, document_serial=2 if offset and fault == 'wrong_document' else 1,
                                 member_offset=offset, groups=rows))
        pages.append(len(result.encode('utf-8')))
        return result

    server = FastMCP('Group paging')
    register(server, SimpleNamespace(retrieval_store=store, _send_and_receive=send))
    _, result = call_tool(server, 'scene_01-add_objects', scene_id=scene, group_ids=groups)
    if fault:
        assert result['status'] == 'error'
        assert store.get_scene(scene)['direct_group_ids'] == []
    else:
        assert not result['failed_group_indices'], result
        assert store.get_scene(scene)['direct_group_ids'] == groups
        assert len(pages) >= 3 and max(pages) < 2 * 1024 * 1024
        _, result = call_tool(server, 'scene_06-get_objects', scene_id=scene, include_ids=True,
                              offset=group_count * size - 1, limit=1)
        assert result['total'] == group_count * size
        assert [row['rhino_guid'] for row in result['objects']] == [catalog[groups[-1]][-1]]


def test_edit_scene_metadata(tmp_path):
    database = tmp_path / "project.sqlite3"
    store = RhinoBeyondStore(database)
    store.upsert_project_file("Hall.3dm")
    legacy = store.create_scene("Entrance")
    scene_id = legacy["scene_id"]
    linked = store.update_scene(scene_id, "Hall.3dm")
    plan = store.create_plan("Study the entrance", scene_ids=[scene_id])

    # Recreate the previous schema while retaining its persisted relationships.
    with closing(sqlite3.connect(database)) as db, db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(scenes)")}
        if "description" in columns:
            db.execute("ALTER TABLE scenes DROP COLUMN description")

    store = RhinoBeyondStore(database)
    restored = store.get_scene(scene_id)
    assert restored["description"] == ""
    assert {key: restored[key] for key in linked} == linked
    assert store.get_plan(plan["plan_id"])["scene_ids"] == [scene_id]

    assert store.update_scene(scene_id, name="  Gallery  ")["revision"] == 2
    assert store.update_scene(scene_id, description="The upper route")["revision"] == 3
    changed = store.update_scene(scene_id, name="Upper gallery", description="Connects two stairs")
    assert (changed["name"], changed["description"], changed["file_name"], changed["revision"]) == (
        "Upper gallery", "Connects two stairs", "Hall.3dm", 4,
    )
    assert store.update_scene(scene_id, name=None, description=None, file_name=None) == changed
    assert store.update_scene(scene_id, name=changed["name"], description=changed["description"],
                              file_name="hall.3dm") == changed

    created = store.create_scene("Hall", description="Exhibition floor")
    store = RhinoBeyondStore(database)
    rows = {scene["scene_id"]: scene for scene in store.list_scenes()["scenes"]}
    assert rows[scene_id]["description"] == "Connects two stairs"
    assert rows[created["scene_id"]]["description"] == "Exhibition floor"
    cleared = store.update_scene(scene_id, name="", description="", file_name="")
    assert (cleared["name"], cleared["description"], cleared["file_name"], cleared["revision"]) == (
        "Untitled scene", "", "", 5,
    )


def test_scene_summarizes_direct_holons(tmp_path):
    store = RhinoBeyondStore(tmp_path / "project.sqlite3")
    model = str(tmp_path / "Hall.3dm")
    gallery_scene = store.create_scene("Upper gallery")["scene_id"]
    stairs_scene = store.create_scene("East stairs")["scene_id"]
    empty_scene = store.create_scene("Empty")["scene_id"]
    gallery_id, stairs_id = "gallery-holon", "stairs-holon"
    gallery_group, stairs_group, stair_object_id = (str(UUID(int=value)) for value in (1, 2, 3))
    stair_object = {"rhino_guid": stair_object_id, "component_id": stairs_id,
                    "object_type": "Brep", "bounds_mm": [0, 0, 0, 100, 200, 300]}
    gallery = {"component_id": gallery_id, "rhino_group_id": gallery_group, "name": "Suspended gallery",
               "scene_ids": [gallery_scene], "child_component_ids": [stairs_id],
               "objects": [], "effective_objects": [stair_object]}
    stairs = {"component_id": stairs_id, "rhino_group_id": stairs_group, "name": "East stairs",
              "scene_ids": [stairs_scene], "parent_component_id": gallery_id, "objects": [stair_object]}

    def inspect(_request):
        return {"status": "success", "complete": True, "editing": {"stable": True}, "model_path": model,
                "components": [dict(row, complete=True, model_path=model) for row in (gallery, stairs)]}

    store.align_components(model, native_inspect=inspect)
    gallery_summary = {"holon_id": gallery_id, "name": "Suspended gallery", "meaning": None}
    stairs_summary = {"holon_id": stairs_id, "name": "East stairs", "meaning": None}
    scene = store.get_scene(gallery_scene)
    assert scene["direct_holons"] == [gallery_summary]
    assert scene["components"] == scene["objects"] == 1
    assert store.get_scene(empty_scene)["direct_holons"] == []

    stairs["scene_ids"].append(gallery_scene)
    store.align_components(model, native_inspect=inspect)
    scene = store.get_scene(gallery_scene)
    assert scene["direct_holons"] == [stairs_summary, gallery_summary]
    assert scene["components"] == scene["objects"] == 1

    def save_stairs(_request):
        return {"status": "success", "component": dict(stairs, complete=True, model_path=model)}

    meaning = "Connects the gallery to the main floor"
    store.upsert_component(model, component_id=stairs_id, meaning=meaning, native_apply=save_stairs)
    stairs_summary["meaning"] = meaning
    assert store.get_scene(gallery_scene)["direct_holons"] == [stairs_summary, gallery_summary]
    assert store.get_scene(stairs_scene)["direct_holons"] == [stairs_summary]

    stairs["scene_ids"].remove(gallery_scene)
    store.align_components(model, native_inspect=inspect)
    assert store.get_scene(gallery_scene)["direct_holons"] == [gallery_summary]
    assert store.get_scene(stairs_scene)["direct_holons"] == [stairs_summary]
    assert [row["rhino_guid"] for row in store.scene_objects(gallery_scene, model, inspect)] == [stair_object_id]

    store.change_scene_objects(gallery_scene, model, [stair_object_id], False, inspect,
                               lambda _model, _ids: ({}, []))
    assert store.get_scene(gallery_scene)["objects"] is None
    assert store.scene_objects(gallery_scene, model, inspect) == []


def test_ordinary_group_scene_membership(tmp_path):
    database = tmp_path / "project.sqlite3"
    store = RhinoBeyondStore(database)
    model = str(tmp_path / "Hall.3dm")
    group, member, nested = (str(UUID(int=i)) for i in range(11, 14))
    scenes = [store.create_scene(name)["scene_id"] for name in ("Hall", "Entry")]

    def observe_groups(_model, ids):
        return {key: {"kind": "ordinary" if key == group else "nested",
                      "member_ids": [member]} for key in ids}

    def observe_objects(path, ids):
        return {key: {"rhino_guid": key, "model_path": path} for key in ids}, set()

    for scene in scenes:
        store.change_scene_objects(scene, model, [member], True, lambda _: None, observe_objects)
        result = store.change_scene_objects(scene, model, [], True, lambda _: None, observe_objects,
                                           group_ids=[group, nested, group], native_groups=observe_groups)
        assert result["failed_group_indices"] == [1]
        assert result["already_present_group_indices"] == [2]

    reopened = RhinoBeyondStore(database)
    for scene in scenes:
        assert reopened.get_scene(scene)["direct_group_ids"] == [group]
        rows = reopened.scene_objects(scene, model, lambda _: None, observe_objects, native_groups=observe_groups)
        assert [row["rhino_guid"] for row in rows] == [member]
    reopened.change_scene_objects(scenes[0], model, [], False, lambda _: None, observe_objects,
                                  group_ids=[group], native_groups=observe_groups)
    assert reopened.get_scene(scenes[0])["direct_group_ids"] == []
    assert reopened.get_scene(scenes[0])["direct_objects"] == 1
    assert reopened.get_scene(scenes[1])["direct_group_ids"] == [group]


@pytest.mark.parametrize('second_view', [
    'holon', 'ordinary', 'nested', 'unavailable', 'changed_members', 'other_model',
    'link_undo', 'changed_token', 'other_document', 'missing_proof',
])
def test_sync_group_observation(tmp_path, monkeypatch, call_tool, second_view):
    model = str(tmp_path / 'Hall.3dm')
    monkeypatch.setenv('RHINOBEYOND_MODEL_PATH', model)
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    scene, other = [store.create_scene(name)['scene_id'] for name in ('Hall', 'Entry')]
    group, member, replacement = (str(UUID(int=n)) for n in (31, 32, 33))
    for target in (scene, other):
        store.change_scene_objects(target, model, [], True, lambda _: None, lambda *_: ({}, set()),
            group_ids=[group], native_groups=lambda *_: {group: dict(kind='ordinary', member_ids=[member])})
    before, other_before = store.get_scene(scene), store.get_scene(other)
    token = str(UUID(int=34))

    def send(payload):
        request = json.loads(payload)
        if request['type'] == 'get_rhino_context':
            return json.dumps(dict(status='success', capabilities=dict(design_components=1,
                component_registry=2, scene_groups=1)))
        # No native mutation is valid: the Holon already covers both Scene links in the first read.
        if request['action'] == 'inspect_many':
            component = dict(component_id='canopy', name='Canopy', rhino_group_id=group,
                model_path=model, complete=True, scene_ids=[scene, other], scene_transfer_tokens={scene: token}, objects=[dict(
                    rhino_guid=member, component_id='canopy', object_type='Brep', bounds_mm=[0, 0, 0, 1, 1, 1])])
            proof = dict(sync_transfer_proof=1, document_serial=42, registry_digest='a' * 64)
            if request.get('history_only'):
                component['objects'] = []
                if second_view == 'link_undo':
                    component.update(scene_ids=[other], scene_transfer_tokens={})
                if second_view == 'changed_token':
                    component['scene_transfer_tokens'] = {scene: replacement}
                if second_view == 'other_document':
                    proof['document_serial'] = 43
                if second_view == 'missing_proof':
                    del proof['registry_digest']
            return json.dumps(dict(status='success', model_path=model, complete=True,
                                   editing={'stable': True}, components=[component], **proof))
        assert request['action'] == 'inspect_scene_groups', request
        kind = second_view if second_view in ('ordinary', 'nested', 'unavailable') else 'holon'
        members = [] if kind == 'unavailable' else [replacement if second_view == 'changed_members' else member]
        path = str(tmp_path / 'Other.3dm') if second_view == 'other_model' else model
        return json.dumps(dict(status='success', model_path=path, document_serial=42, member_offset=0,
            groups={group: dict(kind=kind, member_ids=members, member_count=len(members),
                membership_digest=sha256(''.join(members).encode('ascii')).hexdigest())}))

    server = FastMCP('Group sync observation')
    register(server, SimpleNamespace(retrieval_store=store, _send_and_receive=send))
    _, result = call_tool(server, 'scene_11-sync_holon', scene_id=scene)
    if second_view == 'holon':
        assert result['status'] == 'executed', result
        for target in (scene, other):
            detail = store.get_scene(target)
            assert detail['direct_group_ids'] == []
            assert [item['holon_id'] for item in detail['direct_holons']] == ['canopy']
        return
    assert store.get_scene(scene) == before
    assert store.get_scene(other) == other_before
    assert result['status'] == 'error', result
    if second_view == 'other_model':
        assert 'mismatched Rhino document' in result['message']
        return
    message = 'same document and registry' if second_view in ('other_document', 'missing_proof') else 'changed between observations'
    assert message in result['message']


@pytest.mark.parametrize('result_view', ['stable', 'cached_link', 'other_document', 'changed_registry', 'nested'])
def test_sync_recovers_db_only_binding(tmp_path, monkeypatch, call_tool, result_view):
    model = str(tmp_path / 'Hall.3dm')
    monkeypatch.setenv('RHINOBEYOND_MODEL_PATH', model)
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    hall, entry = [store.create_scene(name)['scene_id'] for name in ('Hall', 'Entry')]
    group, member, token = (str(UUID(int=n)) for n in (41, 42, 43))
    scenes = sorted([hall, entry]) if result_view == 'cached_link' else [entry]
    stored = dict(component_id='canopy', name='Canopy', rhino_group_id=group, model_path=model, complete=True,
        scene_ids=scenes, objects=[dict(rhino_guid=member, component_id='canopy', object_type='Brep',
                                      bounds_mm=[0, 0, 0, 1, 1, 1])])
    proof = dict(document_serial=42, registry_digest='a' * 64)
    batch = dict(status='success', model_path=model, complete=True, editing={'stable': True}, sync_transfer_proof=1, **proof)
    store.align_components(model, native_inspect=lambda _: dict(batch, components=[stored]))
    old_group, old_member, old_token = (str(UUID(int=n)) for n in (44, 45, 46))
    previous = dict(component_id='previous', name='Previous', rhino_group_id=old_group, model_path=model, complete=True,
        scene_ids=[hall], scene_transfer_tokens={hall: old_token}, objects=[dict(
            rhino_guid=old_member, component_id='previous', object_type='Brep', bounds_mm=[0, 0, 0, 1, 1, 1])])
    store.change_scene_objects(hall, model, [], True, lambda _: None, lambda *_: ({}, set()), group_ids=[old_group],
                               native_groups=lambda *_: {old_group: dict(kind='ordinary', member_ids=[old_member])})
    store.upsert_component(model, component_id='previous', rhino_group_id=old_group, native_apply=lambda _: dict(
        status='success', component=previous, prior_scene_transfer_tokens={}))
    store.change_component_membership(model, 'previous', hall, 'remove', native_apply=lambda _: dict(
        status='success', component_id='previous', scene_id=hall, operation='remove', changed=True, mutation_applied=True,
        model_path=model, rhino_group_id=old_group, scene_ids=[]))
    store.change_scene_objects(hall, model, [], True, lambda _: None, lambda *_: ({}, set()), group_ids=[group],
                               native_groups=lambda *_: {group: dict(kind='ordinary', member_ids=[member])})
    before = {scene: store.get_scene(scene) for scene in (hall, entry)}
    writes = []

    def send(payload):
        req = json.loads(payload)
        if req['type'] == 'get_rhino_context':
            return json.dumps(dict(status='success', capabilities=dict(design_components=1, component_registry=2, scene_groups=1)))
        if req['action'] == 'inspect_many':
            if req.get('history_only'):
                assert 'registrations' not in req
                if req['component_ids'] == ['previous']:
                    return json.dumps(dict(batch, components=[dict(previous, scene_ids=[], objects=[])]))
                assert req['component_ids'] == ['canopy']
                return json.dumps(dict(batch, components=[], problems=[dict(component_id='canopy', code='invalid_binding')]))
            matches = [seed for seed in req['registrations'] if seed['rhino_group_id'] == group]
            rows = [dict(stored, recovered_binding=True, promotion_witness='c' * 64)] if matches else []
            return json.dumps(dict(batch, components=rows))
        if req['action'] == 'inspect_scene_groups':
            observed = any(seed['rhino_group_id'] == group for seed in req.get('registrations', []))
            kind = 'holon' if observed else 'ordinary'
            if result_view == 'nested':
                kind = 'nested'
            page = dict(proof)
            if result_view == 'other_document':
                page['document_serial'] = 43
            if result_view == 'changed_registry':
                page['registry_digest'] = 'b' * 64
            return json.dumps(dict(status='success', model_path=model, member_offset=0, **page, groups={group:
                dict(kind=kind, member_ids=[member], member_count=1, membership_digest=sha256(member.encode('ascii')).hexdigest())}))
        writes.append(req['action'])
        assert req['action'] == 'promote_scene_group' and req['expected_document_serial'] == proof['document_serial']
        assert [seed['component_id'] for seed in req['registrations']] == ['canopy']
        assert req['add_scene_ids'] == [hall] and req['expected_scene_ids'] == [entry]
        moved = dict(stored, scene_ids=sorted([hall, entry]), scene_transfer_tokens={hall: token})
        return json.dumps(dict(status='success', component=moved))

    server = FastMCP('Saved Scene recovery')
    register(server, SimpleNamespace(retrieval_store=store, _send_and_receive=send))
    _, result = call_tool(server, 'scene_11-sync_holon', scene_id=hall)
    if result_view != 'stable':
        assert result['status'] == 'error' and not writes, result
        assert {scene: store.get_scene(scene) for scene in (hall, entry)} == before
        return
    assert result['status'] == 'executed' and writes == ['promote_scene_group'], result
    assert store.get_scene(hall)['direct_group_ids'] == []
    for scene in (hall, entry):
        assert [item['holon_id'] for item in store.get_scene(scene)['direct_holons']] == ['canopy']


@pytest.mark.parametrize('route', ['upsert', 'sync', 'lost_reply', 'lost_then_undo', 'no_proof', 'old_bridge', 'bad_candidate'])
def test_scene_group_becomes_holon(tmp_path, route):
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    model = str(tmp_path / 'model.3dm')
    group, member = map(lambda n: str(UUID(int=n)), (20, 21))
    first, second = [store.create_scene(name)['scene_id'] for name in ('Hall', 'Entry')]
    archive: dict[str, Any] = dict(component_id='canopy', name='Canopy', rhino_group_id=group, scene_ids=[first], model_path=model,
                   complete=True, objects=[dict(rhino_guid=member, component_id='canopy', object_type='Brep',
                                                bounds_mm=[0, 0, 0, 1, 1, 1])])
    observed = archive
    receipt = str(UUID(int=22))
    bad_group = str(UUID(int=23))
    writes = []

    def bridge(request):
        if request['action'] == 'inspect_many':
            selected = (observed['component_id'] in (request['component_ids'] or [])
                        or request.get('scene_id') in observed['scene_ids']
                        or observed['rhino_group_id'] in request.get('discover_group_ids', [])
                        and observed.get('availability') != 'unregistered')
            return dict(status='success', components=[dict(observed, promotion_witness='c' * 64)] if selected else [], model_path=model, complete=True,
                        editing={'stable': True}, sync_transfer_proof=0 if route == 'old_bridge' else 1,
                        document_serial=42, registry_digest='a' * 64,
                        problems=[dict(code='invalid_binding', group_id=bad_group)] if route == 'bad_candidate' else [])
        writes.append(request['action'])
        if request['action'] == 'upsert':
            archive['scene_ids'] = request['ordinary_scene_links'][group]
            archive['scene_transfer_tokens'] = {scene: str(UUID(int=22)) for scene in archive['scene_ids']}
            return dict(status='success', component=archive, prior_scene_transfer_tokens={})
        else:
            assert request['action'] == 'promote_scene_group'
            assert request['add_scene_ids'] == [second]  # first already linked; do not write it again
            archive['scene_ids'] = sorted(set(archive['scene_ids']) | {second})
            if route != 'no_proof':
                archive['scene_transfer_tokens'] = {second: receipt}
            if route in ('lost_reply', 'lost_then_undo'):
                raise TimeoutError('reply lost after Holon changed')
        return dict(status='success', component=archive)

    for scene in (first, second):
        store.change_scene_objects(scene, model, [], True, lambda _: None, lambda *_: ({}, set()),
            group_ids=[group], native_groups=lambda *_: {group: {'kind': 'ordinary', 'member_ids': [member]}})
    if route == 'bad_candidate':
        store.change_scene_objects(first, model, [], True, lambda _: None, lambda *_: ({}, set()),
            group_ids=[bad_group], native_groups=lambda *_: {bad_group: {'kind': 'ordinary', 'member_ids': [bad_group]}})
        before = store.get_scene(first)
        with pytest.raises(ValueError, match='candidate Scene transfer group could not be verified'):
            store.align_components(model, scene_id=first, native_inspect=bridge)
        assert not writes and store.get_scene(first) == before
        return
    if route == 'upsert':
        store.upsert_component(model, component_id='canopy', rhino_group_id=group, native_apply=bridge)
        assert writes == ['upsert']
    else:
        if route in ('no_proof', 'old_bridge'):
            error = ComponentReconciliationError if route == 'no_proof' else ValueError
            with pytest.raises(error, match='proof|prove|witness'):
                store.align_components(model, scene_id=first, native_inspect=bridge)
            assert writes == (['promote_scene_group'] if route == 'no_proof' else [])
            assert all(store.get_scene(scene)['direct_group_ids'] == [group] for scene in (first, second))
            return
        if route in ('lost_reply', 'lost_then_undo'):
            with pytest.raises(ComponentReconciliationError):
                store.align_components(model, scene_id=first, native_inspect=bridge)
            assert all(store.get_scene(scene)['direct_group_ids'] == [group] for scene in (first, second))
        if route == 'lost_then_undo':
            observed = dict(archive, scene_ids=[], availability='unregistered', objects=[], ordinary_group=True,
                            scene_transfer_tokens={}, undone_scene_transfers={second: receipt})
            store.align_components(model, scene_id=second, native_inspect=bridge)
            store.change_scene_objects(second, model, [], False, lambda _: None, lambda *_: ({}, set()), group_ids=[group])
            before = store.get_scene(second)
            observed = archive
            with pytest.raises(ValueError, match='explicitly removed ordinary Scene link'):
                store.align_components(model, scene_id=second, native_inspect=bridge)
            assert store.get_scene(second) == before and writes == ['promote_scene_group']
            return
        store.align_components(model, scene_id=first, native_inspect=bridge)
        assert writes == ['promote_scene_group']
    for scene in (first, second):
        assert store.get_scene(scene)['direct_group_ids'] == []
        assert store.get_scene(scene)['direct_holons'][0]['holon_id'] == 'canopy'
        assert [row['rhino_guid'] for row in store.scene_objects(scene, model, bridge)] == [member]

    if route == 'upsert':
        return
    link_undone = dict(archive, scene_ids=[first], scene_transfer_tokens={}, reverted_scene_transfers={second: receipt})
    registration_undone = dict(archive, scene_ids=[], availability='unregistered', ordinary_group=True,
                               objects=[], scene_transfer_tokens={}, undone_scene_transfers={second: receipt})
    if route == 'sync':
        observed = link_undone
        store.align_components(model, scene_id=second, native_inspect=bridge)
        assert store.get_scene(second)['direct_holons'] == []

    observed = registration_undone
    store.align_components(model, scene_id=second, native_inspect=bridge)
    # The already linked Scene had no moved link. Only the second one has Undo proof.
    assert store.get_scene(first)['direct_group_ids'] == []
    assert store.get_scene(second)['direct_group_ids'] == [group]
    observed = link_undone
    store.align_components(model, scene_id=second, native_inspect=bridge)
    assert store.get_scene(second)['direct_group_ids'] == [group]
    assert store.get_scene(second)['direct_holons'] == []
    if route == 'lost_reply':
        store.change_scene_objects(second, model, [], False, lambda _: None, lambda *_: ({}, set()), group_ids=[group])
    observed = archive
    if route == 'lost_reply':
        before = store.get_scene(second)
        with pytest.raises(ValueError, match='explicitly removed ordinary Scene link'):
            store.align_components(model, scene_id=second, native_inspect=bridge)
        assert store.get_scene(second) == before
    else:
        store.align_components(model, scene_id=second, native_inspect=bridge)
        assert store.get_scene(second)['direct_group_ids'] == []
        assert store.get_scene(second)['direct_holons'][0]['holon_id'] == 'canopy'
    assert writes == ['promote_scene_group']


@pytest.mark.parametrize('group_kind', [
    'ordinary', 'nested', 'unavailable', 'explicit_unregister', 'other_registration', 'other_model', 'removed', 'lost_registration',
])
def test_registration_undo_restores_only_proven_transfer(tmp_path, group_kind):
    database = tmp_path / 'db.sqlite3'
    store = RhinoBeyondStore(database)
    model = str(tmp_path / 'Hall.3dm')
    group, member, receipt, other_receipt = [str(UUID(int=n)) for n in range(50, 54)]
    scene = store.create_scene('Hall')['scene_id']
    archive = dict(component_id='canopy', name='Canopy', rhino_group_id=group, model_path=model,
                   complete=True, scene_ids=[scene], objects=[dict(rhino_guid=member, component_id='canopy',
                     object_type='Brep', bounds_mm=[0, 0, 0, 1, 1, 1])], scene_transfer_tokens={scene: receipt})
    current = archive

    def bridge(request):
        if request['action'] == 'upsert':
            if group_kind == 'lost_registration':
                raise TimeoutError('reply lost after registration')
            return dict(status='success', component=archive, prior_scene_transfer_tokens={})
        assert request['action'] == 'inspect_many'
        return dict(status='success', components=[current], model_path=model, complete=True, editing={'stable': True},
                    sync_transfer_proof=1, document_serial=42, registry_digest='a' * 64)

    def groups(_model, ids):
        kind = 'holon'
        if current.get('availability') == 'unregistered':
            kind = group_kind if group_kind in ('nested', 'unavailable') else 'ordinary'
        return {key: dict(kind=kind, member_ids=[] if kind == 'unavailable' else [member]) for key in ids}

    store.change_scene_objects(scene, model, [], True, lambda _: None, lambda *_: ({}, set()),
        group_ids=[group], native_groups=lambda *_: {group: {'kind': 'ordinary', 'member_ids': [member]}})
    if group_kind == 'lost_registration':
        with pytest.raises(ComponentReconciliationError):
            store.upsert_component(model, component_id='canopy', rhino_group_id=group, native_apply=bridge)
        assert store.get_scene(scene)['direct_group_ids'] == [group]
        store.align_components(model, scene_id=scene, native_inspect=bridge, native_groups=groups)
    else:
        store.upsert_component(model, component_id='canopy', rhino_group_id=group, native_apply=bridge)
    store = RhinoBeyondStore(database)
    assert store.get_scene(scene)['direct_group_ids'] == []
    current = dict(archive, availability='unregistered', objects=[], scene_transfer_tokens={},
                   ordinary_group=group_kind not in ('nested', 'unavailable'))
    if group_kind != 'explicit_unregister':
        current['undone_scene_transfers'] = {scene: other_receipt if group_kind == 'other_registration' else receipt}
    if group_kind == 'other_model':
        current['model_path'] = str(tmp_path / 'Other.3dm')
        with pytest.raises(ValueError, match='different document'):
            store.align_components(model, scene_id=scene, native_inspect=bridge, native_groups=groups)
        assert store.get_scene(scene)['direct_group_ids'] == []
        assert store.get_scene(scene)['direct_holons'][0]['holon_id'] == 'canopy'
        return
    store.align_components(model, scene_id=scene, native_inspect=bridge, native_groups=groups)
    result = store.get_scene(scene)
    assert result['direct_holons'] == []
    assert result['direct_group_ids'] == ([group] if group_kind in ('ordinary', 'removed', 'lost_registration') else [])
    if group_kind == 'removed':
        store.change_scene_objects(scene, model, [], False, lambda _: None, lambda *_: ({}, set()), group_ids=[group])
        assert store.align_components(model, scene_id=scene, native_inspect=bridge, native_groups=groups)['changed'] == 0
        current = archive
        with pytest.raises(ValueError, match='explicitly removed ordinary Scene link'):
            store.align_components(model, scene_id=scene, native_inspect=bridge, native_groups=groups)
        assert store.get_scene(scene)['direct_group_ids'] == store.get_scene(scene)['direct_holons'] == []
        return
    if group_kind not in ('ordinary', 'lost_registration'):
        return
    assert store.align_components(model, scene_id=scene, native_inspect=bridge, native_groups=groups)['changed'] == 0
    current = archive
    store.align_components(model, scene_id=scene, native_inspect=bridge, native_groups=groups)
    result = store.get_scene(scene)
    assert result['direct_group_ids'] == []
    assert result['direct_holons'][0]['holon_id'] == 'canopy'


@pytest.mark.parametrize('fault', ['missing_proof', 'stale_token', 'changed_unrelated'])
def test_active_upsert_only_retires_proven(tmp_path, fault):
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    model = str(tmp_path / 'Hall.3dm')
    group, member, stale, fresh = [str(UUID(int=n)) for n in range(71, 75)]
    hall, entry = [store.create_scene(name)['scene_id'] for name in ('Hall', 'Entry')]
    archive = dict(component_id='canopy', name='Canopy', rhino_group_id=group, scene_ids=[], model_path=model,
                   complete=True, objects=[dict(rhino_guid=member, component_id='canopy', object_type='Brep',
                                                bounds_mm=[0, 0, 0, 1, 1, 1])])
    args = dict(component_id='canopy', rhino_group_id=group)
    store.upsert_component(model, **args, native_apply=lambda _: dict(status='success', component=archive))
    store.change_scene_objects(hall, model, [], True, lambda _: None, lambda *_: ({}, set()),
        group_ids=[group], native_groups=lambda *_: {group: dict(kind='ordinary', member_ids=[member])})
    before = store.get_scene(hall)
    prior_tokens = {hall: stale, entry: stale}
    tokens = dict(prior_tokens, **{hall: fresh})
    if fault == 'stale_token':
        tokens[hall] = stale
    if fault == 'changed_unrelated':
        tokens[entry] = fresh
    observed = dict(archive, scene_ids=[hall], scene_transfer_tokens=tokens)
    reply: dict[str, Any] = dict(status='success', component=observed)
    if fault != 'missing_proof':
        reply['prior_scene_transfer_tokens'] = prior_tokens
    requests = []

    def bridge(request):
        requests.append(request['action'])
        return reply

    with pytest.raises(ComponentReconciliationError, match='Scene transfer acknowledgement'):
        store.upsert_component(model, **args, native_apply=bridge)
    assert requests == ['upsert'] and store.get_scene(hall) == before


def test_sync_counts_net_ordinary_links(tmp_path):
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    model = str(tmp_path / 'Hall.3dm')
    scene = store.create_scene('Hall')['scene_id']
    group_a, group_b, replacing, *fillers = [str(UUID(int=n)) for n in range(100, 166)]
    snapshots = {}
    calls = []

    def bridge(request):
        action = request['action']
        calls.append(action)
        if action == 'upsert':
            key = request['component_id']
            group = request['rhino_group_id']
            assert request['ordinary_scene_links'][group] == [scene]
            snapshots[key] = dict(component_id=key, name=key, rhino_group_id=group, model_path=model,
                complete=True, scene_ids=[scene], scene_transfer_tokens={scene: group}, objects=[dict(
                    rhino_guid=group, component_id=key, object_type='Brep', bounds_mm=[0, 0, 0, 1, 1, 1])])
            return dict(status='success', component=snapshots[key], prior_scene_transfer_tokens={})
        if action == 'promote_scene_group':
            item = snapshots[request['component_id']]
            item['scene_ids'] = request['add_scene_ids']
            item['scene_transfer_tokens'] = dict.fromkeys(request['add_scene_ids'], replacing)
            return dict(status='success', component=item)
        assert action == 'inspect_many'
        return dict(status='success', components=list(snapshots.values()), model_path=model, complete=True,
                    editing={'stable': True}, sync_transfer_proof=1)

    def add(ids):
        result = store.change_scene_objects(scene, model, [], True, lambda _: None, lambda *_: ({}, set()),
            group_ids=ids, native_groups=lambda _, keys: {key: {'kind': 'ordinary', 'member_ids': [key]} for key in keys})
        assert result['failed_group_indices'] == []

    add([group_a, group_b])
    for key, group in (('a', group_a), ('b', group_b)):
        store.upsert_component(model, component_id=key, rhino_group_id=group, native_apply=bridge)
        snapshots[key].update(availability='unregistered', objects=[], ordinary_group=True,
                              undone_scene_transfers=snapshots[key].pop('scene_transfer_tokens'))
    add([replacing, *fillers])
    # A separately active Holon is eligible to retire one ordinary link, not two.
    snapshots['replacement'] = dict(component_id='replacement', name='replacement', rhino_group_id=replacing,
        model_path=model, complete=True, scene_ids=[], promotion_witness='c' * 64, objects=[dict(rhino_guid=replacing,
            component_id='replacement', object_type='Brep', bounds_mm=[0, 0, 0, 1, 1, 1])])
    before = store.get_scene(scene)
    calls.clear()
    with pytest.raises(ValueError, match='group limit'):
        store.align_components(model, native_inspect=bridge)
    assert calls == ['inspect_many'] and store.get_scene(scene) == before

    store.change_scene_objects(scene, model, [], False, lambda _: None, lambda *_: ({}, set()), group_ids=fillers[:1])
    store.align_components(model, native_inspect=bridge)
    at_limit = store.get_scene(scene)
    assert set(at_limit['direct_group_ids']) == {group_a, group_b, *fillers[1:]}
    assert [row['holon_id'] for row in at_limit['direct_holons']] == ['replacement']
    assert store.align_components(model, native_inspect=bridge)['changed'] == 0
    assert store.get_scene(scene) == at_limit


@pytest.mark.parametrize('fault', [None, 'byte_limit', 'missing', 'duplicate', 'document', 'changed', 'version', 'link_limit'])
def test_scene_sync_pages_retired_transfers(tmp_path, fault):
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    model = str(tmp_path / 'Hall.3dm')
    scene = store.create_scene('Hall')['scene_id']
    rows, calls = {}, []
    proof = dict(document_serial=42, registry_digest='a' * 64, sync_transfer_proof=1)

    def bridge(request):
        action = request['action']
        calls.append(action)
        if action == 'inspect_many':
            selected = request['component_ids']
            if request.get('history_only') and fault == 'byte_limit' and len(selected) > 32:
                return dict(status='error', error_code='scene_transfer_page_limit', mutation_applied=False)
            snapshots = [rows[key] for key in selected]
            result = dict(status='success', components=snapshots, model_path=model, complete=True,
                          editing={'stable': True}, **proof)
            if request.get('history_only') and len(selected) == 1:
                if fault == 'missing':
                    result['components'] = []
                elif fault == 'duplicate':
                    result['components'] = [snapshots[0], snapshots[0]]
                elif fault == 'document':
                    result['document_serial'] = 43
                elif fault == 'changed':
                    result['registry_digest'] = 'b' * 64
                elif fault == 'version':
                    result['sync_transfer_proof'] = 0
            return result
        item = rows[request['component_id']]
        if action == 'upsert':
            return dict(status='success', component=item, prior_scene_transfer_tokens={})
        assert action == 'change_membership'
        item['scene_ids'] = []
        return dict(status='success', component_id=item['component_id'], rhino_group_id=item['rhino_group_id'],
                    model_path=model, scene_id=scene, operation='remove', changed=True, mutation_applied=True, scene_ids=[])

    def register(index):
        group, token = [str(UUID(int=index * 2 + i)) for i in (1, 2)]
        key = f'holon-{index:02d}'
        store.change_scene_objects(scene, model, [], True, lambda _: None, lambda *_: ({}, set()),
            group_ids=[group], native_groups=lambda *_: {group: dict(kind='ordinary', member_ids=[group])})
        rows[key] = dict(component_id=key, name=key, rhino_group_id=group, model_path=model, complete=True,
                         scene_ids=[scene], scene_transfer_tokens={scene: token}, objects=[dict(
                             rhino_guid=group, component_id=key, object_type='Brep', bounds_mm=[0, 0, 0, 1, 1, 1])])
        store.upsert_component(model, component_id=key, rhino_group_id=group, native_apply=bridge)
        return key, group, token

    for index in range(64):
        key, _, _ = register(index)
        store.change_component_membership(model, key, scene, 'remove', native_apply=bridge)
    key, group, _ = register(64)
    store.change_component_membership(model, key, scene, 'remove', native_apply=bridge)
    rows[key].update(availability='unregistered', ordinary_group=True, objects=[],
                     undone_scene_transfers=rows[key].pop('scene_transfer_tokens'))
    active, _, _ = register(65)
    other = store.create_scene('Other')['scene_id']
    other_group = rows['holon-00']['rhino_group_id']
    store.change_scene_objects(other, model, [], True, lambda _: None, lambda *_: ({}, set()), group_ids=[other_group],
        native_groups=lambda _, ids: {k: dict(kind='ordinary', member_ids=[k]) for k in ids})
    other_before = store.get_scene(other)
    if fault == 'link_limit':
        fillers = [str(UUID(int=i)) for i in range(1000, 1064)]
        result = store.change_scene_objects(scene, model, [], True, lambda _: None, lambda *_: ({}, set()),
            group_ids=fillers, native_groups=lambda _, ids: {k: dict(kind='ordinary', member_ids=[k]) for k in ids})
        assert result['failed_group_indices'] == []
    before = store.get_scene(scene)
    calls.clear()

    def sync():
        return store.align_components(model, scene_id=scene, native_inspect=bridge,
            native_groups=lambda _, ids: {k: dict(kind='ordinary', member_ids=[k]) for k in ids})

    if fault not in (None, 'byte_limit'):
        with pytest.raises(ValueError, match='group limit' if fault == 'link_limit' else 'Scene transfer history'):
            sync()
        assert store.get_scene(scene) == before
    else:
        assert sync()['checked'] == 66
        after = store.get_scene(scene)
        assert after['direct_group_ids'] == [group]
        assert [row['holon_id'] for row in after['direct_holons']] == [active]
    assert calls == ['inspect_many'] * (5 if fault == 'byte_limit' else 3)
    assert store.get_scene(other) == other_before


def test_scene_name_projection_is_model_bound(tmp_path):
    store = RhinoBeyondStore(tmp_path / 'db.sqlite3')
    main, other_a, other_b = [store.create_scene(name)['scene_id'] for name in ('Hall', 'Keep A', 'Keep B')]
    targets = [(str(tmp_path / model), str(UUID(int=number)), other) for model, number, other in (
        ('one.3dm', 40, other_a), ('two.3dm', 41, other_b))]
    displayed = {}
    for model, group, other in targets:
        for scene in (main, other):
            store.change_scene_objects(scene, model, [], True, lambda _: None, lambda *_: ({}, set()),
                group_ids=[group], native_groups=lambda *_: {group: {'kind': 'ordinary', 'member_ids': []}})

    def project(target):
        model, group, _ = target

        def document(request):
            assert request['expected_model_path'] == store._component_model_path(model)
            assert all(row['group_ids'] == [group] for row in request['scenes'])
            displayed[model] = {row['name'] for row in request['scenes']}

        store.project_scene_names(model, document)

    for target in targets:
        project(target)
    store.update_scene(main, name='Renamed hall')
    project(targets[0])
    assert list(displayed.values()) == [{'Renamed hall', 'Keep A'}, {'Hall', 'Keep B'}]
    project(targets[1])
    assert list(displayed.values()) == [{'Renamed hall', 'Keep A'}, {'Renamed hall', 'Keep B'}]
    assert store.get_scene(main)['direct_group_ids'] == [target[1] for target in targets]
