from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import sys
import threading

from almond_mcp.retrieval_store import AlmondStore
from dashboard.server import DashboardServer


def create_sample(path):
    """Record two design Loops through the producer used by Almond."""
    store = AlmondStore(path)
    for name in ("Lobby.3dm", "Courtyard.3dm"):
        store.upsert_project_file(name)
    store.create_scene("로비 입구", file_name="Lobby.3dm")
    garden = store.create_scene("안뜰", file_name="Courtyard.3dm")
    survey = store.create_phase("기본 설계")
    review = store.create_phase("설계 검토")
    plan = store.create_plan(
        goal="입구의 동선과 개구부를 검토한다.", title="입구 설계", scope="component",
        phase_id=survey["phase_id"], scene_ids=[garden["scene_id"]], file_name=["Lobby.3dm"],
    )
    store.create_plan(goal="안뜰을 검토한다.", title="안뜰 검토", scope="component",
                      phase_id=review["phase_id"], scene_ids=[garden["scene_id"]], file_name=["Courtyard.3dm"],
                      previous_id=plan["plan_id"])

    plan_id, step_id = plan["plan_id"], plan["steps"][0]["step_id"]
    store.execute_looping(plan_id, feedback="기존 입구 검토")
    store.update_plan_step(plan_id, step_id, takeaways="기존 입구 유지", output_refs=["drawings/old.pdf"])
    store.execute_looping(plan_id, feedback="새 입구 검토")
    store.update_plan_step(plan_id, step_id, takeaways="새 입구 확장",
                           input_refs=["named view: Entrance"], output_refs=["file: drawings/new.pdf", "layout: A-101"])
    # A newly introduced field on the selected Loop must not require a Dashboard code edit.
    with closing(sqlite3.connect(path)) as fixture, fixture:
        fixture.execute("ALTER TABLE generation_loop_steps ADD COLUMN fixture_review_note TEXT")
        fixture.execute("UPDATE generation_loop_steps SET fixture_review_note=? WHERE plan_id=? AND loop_no=2 AND step_id=?",
                        ("현재 회차 추가 항목", plan_id, step_id))
    return plan_id, step_id, survey["phase_id"], garden["scene_id"]


def add_loop_display_sample(path, plan_id):
    # Extend one saved read record, not the application or its SQLite schema.
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.execute("""UPDATE generation_plan_revisions SET snapshot_json=json_set(snapshot_json,
                          '$.review_url', 'https://example.com/entrance', '$.snapshot_json', 'internal')
                          WHERE plan_id=? AND (loop_no, revision)=(SELECT loop_no, revision
                          FROM generation_plans WHERE plan_id=?)""", (plan_id, plan_id))
        writer.execute("UPDATE generation_plan_revisions SET snapshot_json=json_set(snapshot_json, '$.loop_created_at', NULL) "
                       "WHERE plan_id=? AND loop_no=1", (plan_id,))
        writer.execute("DELETE FROM generation_plan_revisions WHERE plan_id=? AND loop_no=0", (plan_id,))


@contextmanager
def serve_database(path):
    with DashboardServer(path) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=5)


if __name__ == "__main__":
    database = Path(sys.argv[1])
    plan, step, phase, _ = create_sample(database)
    add_loop_display_sample(database, plan)
    with serve_database(database) as server:
        print(json.dumps({"url": server.url, "plan": plan, "step": step, "phase": phase}), flush=True)
        sys.stdin.read()
