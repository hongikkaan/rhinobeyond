import json
from types import SimpleNamespace
from uuid import UUID

from fastmcp import FastMCP

from rhinobeyond.scene.tools import register
from rhinobeyond.retrieval_store import RhinoBeyondStore


GROUP = str(UUID(int=1))
MEMBER = str(UUID(int=2))


def holon_server(store, bridge):
    server = FastMCP('Holon workflow')

    def send(payload):
        request = json.loads(payload)
        if request['type'] == 'get_rhino_context':
            return json.dumps({'status': 'success', 'capabilities': {
                'design_components': 1, 'component_registry': 2, 'component_scene_membership': 1,
                'component_group_inference': 1,
            }})
        return json.dumps(bridge(request))

    register(server, SimpleNamespace(retrieval_store=store, _send_and_receive=send))
    return server


def test_register_and_align_group_without_a_scene(tmp_path):
    model = str(tmp_path / 'Atrium.3dm')
    database = tmp_path / 'project.sqlite3'
    store = RhinoBeyondStore(database)
    archive = {}

    def bridge(request):
        if request['action'] == 'upsert':
            assert request['name'] is None
            assert request['expected_scene_ids'] == []
            assert 'scene_ids' not in request
            archive.update(component_id=request['component_id'], name='Canopy supports',
                           rhino_group_id=GROUP, scene_ids=[], model_path=request['expected_model_path'],
                           complete=True, objects=[{'rhino_guid': MEMBER, 'component_id': request['component_id'],
                                                    'object_type': 'Brep', 'bounds_mm': [0, 0, 0, 1, 1, 1]}])
            return {'status': 'success', 'component': archive}
        if request['action'] == 'inspect':
            return {'status': 'success', 'component': archive}
        assert request['action'] == 'inspect_many'
        return {'status': 'success', 'components': [archive], 'model_path': request['expected_model_path'],
                'complete': True, 'editing': {'stable': True}}

    registered = store.upsert_component(model, rhino_group_id=GROUP, native_apply=bridge)
    holon_id = registered['component_id']
    reopened = RhinoBeyondStore(database)
    assert [holon['component_id'] for holon in reopened.list_components(model)] == [holon_id]
    live = reopened.get_component(holon_id, live=True, native_inspect=bridge)
    assert (live['name'], live['rhino_group_id'], live['object_ids'], live['scene_ids']) == (
        'Canopy supports', GROUP, [MEMBER], [],
    )
    assert reopened.align_components(model, native_inspect=bridge)['changed'] == 0
    assert reopened.sync_component(model, holon_id, native_inspect=bridge)['scene_ids'] == []


def test_meaning_can_be_edited_and_cleared(tmp_path, monkeypatch, call_tool):
    model = str(tmp_path / 'Atrium.3dm')
    monkeypatch.setenv('RHINOBEYOND_MODEL_PATH', model)
    database = tmp_path / 'project.sqlite3'
    store = RhinoBeyondStore(database)
    archive = {}

    def bridge(request):
        if request['action'] == 'upsert':
            assert 'meaning' not in request
            handle = request['component_id']
            archive.update(component_id=handle, name='Canopy', rhino_group_id=GROUP,
                           scene_ids=[], model_path=request['expected_model_path'], complete=True,
                           objects=[{'rhino_guid': MEMBER, 'component_id': handle,
                                     'object_type': 'Brep', 'bounds_mm': [0, 0, 0, 1, 1, 1]}])
            return {'status': 'success', 'component': archive}
        assert request['action'] == 'inspect_many'
        return {'status': 'success', 'components': [archive], 'model_path': request['expected_model_path'],
                'complete': True, 'editing': {'stable': True}}

    handle = store.upsert_component(model, name='Canopy', object_ids=[MEMBER], native_apply=bridge)['component_id']
    assert store.get_component(handle)['meaning'] is None

    def edit(server, **options):
        result, payload = call_tool(server, 'scene_13-upsert_holon', holon_id=handle, **options)
        assert not result.is_error, payload

    server = holon_server(store, bridge)
    edit(server, meaning='Shades the entry')
    edit(server, meaning='Shelters the queue')
    edit(server)
    reopened = RhinoBeyondStore(database)
    assert reopened.sync_component(model, handle, native_inspect=bridge)['meaning'] == 'Shelters the queue'
    assert reopened.get_component(handle)['rhino_group_id'] == GROUP
    reopened_server = holon_server(reopened, bridge)
    edit(reopened_server, meaning=None)
    _, detail = call_tool(reopened_server, 'scene_05-get_holon', holon_id=handle)
    assert detail['holon']['meaning'] is None


def test_edit_only_one_scene_link_and_keep_last_unlinked_holon(tmp_path, monkeypatch, call_tool):
    model = str(tmp_path / 'Atrium.3dm')
    monkeypatch.setenv('RHINOBEYOND_MODEL_PATH', model)
    store = RhinoBeyondStore(tmp_path / 'project.sqlite3')
    first, second, third = (store.create_scene(name)['scene_id'] for name in ('Canopy', 'Hall', 'Garden'))
    archive = {}
    writes = []
    lose_reply = False

    def bridge(request):
        if request['action'] == 'upsert':
            handle = request['component_id']
            archive.update(component_id=handle, name='Canopy', rhino_group_id=GROUP,
                           scene_ids=[], model_path=request['expected_model_path'], complete=True,
                           objects=[{'rhino_guid': MEMBER, 'component_id': handle,
                                     'object_type': 'Brep', 'bounds_mm': [0, 0, 0, 1, 1, 1]}])
            return {'status': 'success', 'component': archive}
        if request['action'] == 'inspect_many':
            return {'status': 'success', 'components': [archive], 'model_path': request['expected_model_path'],
                    'complete': True, 'editing': {'stable': True}}
        assert request['action'] == 'change_membership'
        writes.append((request['scene_id'], request['operation']))
        assert 'scene_ids' not in request
        previous = set(archive['scene_ids'])
        if set(request['expected_scene_ids']) != previous:
            return {'status': 'error', 'error_code': 'component_scene_membership_mismatch',
                    'mutation_applied': False, 'requires_reconciliation': True}
        assert request['expected_related'][archive['component_id']]['availability'] == archive.get('availability', 'present')
        scene_id = request['scene_id']
        updated = previous | {scene_id} if request['operation'] == 'add' else previous - {scene_id}
        archive['scene_ids'] = sorted(updated)
        if lose_reply:
            raise TimeoutError('Native response lost after archive update')
        return {**archive, 'status': 'success', 'operation': request['operation'], 'scene_id': scene_id,
                'changed': previous != updated, 'mutation_applied': previous != updated}

    holon_id = store.upsert_component(model, name='Canopy', object_ids=[MEMBER], meaning='Shades the entry',
                                     native_apply=bridge)['component_id']

    def change(scene_id, operation):
        return store.change_component_membership(model, holon_id, scene_id, operation, native_apply=bridge)

    change(first, 'add')
    change(second, 'add')
    change(third, 'add')
    removed = change(second, 'remove')
    repeated = change(second, 'remove')
    assert removed['changed'] is True
    assert repeated['changed'] is False and repeated['revision'] == removed['revision']
    assert store.get_component(holon_id)['scene_ids'] == sorted([first, third])
    assert store.get_scene(first)['revision'] == store.get_scene(third)['revision'] == 1

    server = holon_server(store, bridge)
    recovery = {'tool': 'scene_11-sync_holon', 'arguments': {'holon_id': holon_id}}
    lose_reply = True
    _, uncertain = call_tool(server, 'scene_14-change_holon_membership', scene_id=first, holon_id=holon_id,
                             operation='remove')
    assert uncertain['mutation_applied'] is None and uncertain['requires_reconciliation'] is True
    assert {key: uncertain['next_step_guide'][key] for key in recovery} == recovery
    assert writes.count((first, 'remove')) == 1
    reopened = RhinoBeyondStore(tmp_path / 'project.sqlite3')
    assert reopened.get_component(holon_id)['scene_ids'] == sorted([first, third])
    assert reopened.get_scene(first)['revision'] == 1
    lose_reply = False
    _, rejected = call_tool(server, 'scene_14-change_holon_membership', scene_id=third, holon_id=holon_id,
                             operation='remove')
    assert rejected['mutation_applied'] is False and rejected['requires_reconciliation'] is True
    assert {key: rejected['next_step_guide'][key] for key in recovery} == recovery
    assert store.get_component(holon_id)['scene_ids'] == sorted([first, third])
    assert store.sync_component(model, holon_id, native_inspect=bridge)['scene_ids'] == [third]

    assert reopened.get_component(holon_id)['scene_ids'] == [third]
    assert writes.count((first, 'remove')) == 1

    change(third, 'remove')
    holon = store.get_component(holon_id)
    assert (holon['name'], holon['meaning'], holon['scene_ids'], holon['rhino_group_id'], holon['object_count']) == (
        'Canopy', 'Shades the entry', [], GROUP, 1,
    )
    assert change(first, 'add')['changed'] is True

    members = archive['objects']
    archive.update(availability='unregistered', objects=[])
    assert store.sync_component(model, holon_id, native_inspect=bridge)['availability'] == 'unregistered'
    archive.update(availability='present', objects=members)
    _, inactive = call_tool(server, 'scene_14-change_holon_membership', scene_id=third, holon_id=holon_id,
                             operation='add')
    assert inactive['mutation_applied'] is False and inactive['requires_reconciliation'] is True
    assert {key: inactive['next_step_guide'][key] for key in recovery} == recovery
    assert archive['scene_ids'] == [first]
    assert store.sync_component(model, holon_id, native_inspect=bridge)['meaning'] == 'Shades the entry'
    assert change(third, 'add')['changed'] is True

    archive.update(availability='missing_group', objects=[])
    assert store.sync_component(model, holon_id, native_inspect=bridge)['availability'] == 'missing_group'
    assert change(third, 'remove')['changed'] is True
    assert store.get_component(holon_id)['availability'] == 'missing_group'


def test_stale_ancestor_blocks_child_scene_write(tmp_path, monkeypatch, call_tool):
    model = str(tmp_path / 'Atrium.3dm')
    monkeypatch.setenv('RHINOBEYOND_MODEL_PATH', model)
    store = RhinoBeyondStore(tmp_path / 'project.sqlite3')
    scene = store.create_scene('Gallery')['scene_id']
    parent_id, child_id = 'component_gallery', 'component_stair'

    def bridge(request):
        if request['action'] == 'inspect_many':
            common = dict(model_path=request['expected_model_path'], complete=True, scene_ids=[scene], objects=[])
            return {'status': 'success', 'model_path': request['expected_model_path'], 'complete': True,
                    'editing': {'stable': True}, 'components': [
                        dict(common, component_id=parent_id, name='Gallery stair assembly', rhino_group_id=GROUP,
                             child_component_ids=[child_id], effective_objects=[]),
                        dict(common, component_id=child_id, name='Stair', rhino_group_id=MEMBER,
                             parent_component_id=parent_id),
                    ]}
        assert request['expected_scene_ids'] == [scene]
        assert request['expected_related'] == {
            parent_id: {'rhino_group_id': GROUP, 'scene_ids': [scene], 'parent_component_id': None, 'availability': 'present'},
            child_id: {'rhino_group_id': MEMBER, 'scene_ids': [scene], 'parent_component_id': parent_id, 'availability': 'present'},
        }
        stale_id = parent_id if request['action'] == 'change_membership' else child_id
        return {'status': 'error', 'error_code': 'component_scene_membership_mismatch',
                'component_ids': [stale_id], 'mutation_applied': False, 'requires_reconciliation': True}

    store.align_components(model, native_inspect=bridge)
    before = store.get_scene(scene)['revision']
    server = holon_server(store, bridge)
    _, rejected = call_tool(server, 'scene_14-change_holon_membership',
                            scene_id=scene, holon_id=child_id, operation='remove')
    assert rejected['mutation_applied'] is False and rejected['requires_reconciliation'] is True
    guide = rejected['next_step_guide']
    assert guide['tool'] == 'scene_11-sync_holon' and guide['arguments'] == {'holon_id': child_id}
    assert parent_id in guide['reason']
    assert 'holon_ids' not in rejected
    _, stale_child = call_tool(server, 'scene_13-upsert_holon', holon_id=parent_id, child_holon_ids=[],
                               object_ids=[MEMBER])
    assert stale_child['requires_reconciliation'] is True and child_id in stale_child['message']
    assert store.get_component(child_id)['scene_ids'] == [scene]
    assert store.get_scene(scene)['revision'] == before
