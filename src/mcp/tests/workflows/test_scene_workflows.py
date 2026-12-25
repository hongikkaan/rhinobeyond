import sqlite3
from contextlib import closing
from uuid import UUID

from almond_mcp.retrieval_store import AlmondStore


def test_edit_scene_metadata(tmp_path):
    database = tmp_path / "project.sqlite3"
    store = AlmondStore(database)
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

    store = AlmondStore(database)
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
    store = AlmondStore(database)
    rows = {scene["scene_id"]: scene for scene in store.list_scenes()["scenes"]}
    assert rows[scene_id]["description"] == "Connects two stairs"
    assert rows[created["scene_id"]]["description"] == "Exhibition floor"
    cleared = store.update_scene(scene_id, name="", description="", file_name="")
    assert (cleared["name"], cleared["description"], cleared["file_name"], cleared["revision"]) == (
        "Untitled scene", "", "", 5,
    )


def test_scene_summarizes_direct_holons(tmp_path):
    store = AlmondStore(tmp_path / "project.sqlite3")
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
