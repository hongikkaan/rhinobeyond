from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import sys
import threading

from almond_mcp.plan.workspace import PlanArtifacts
from almond_mcp.retrieval_store import AlmondStore
from dashboard.server import DashboardServer


def create_sample(path):
    """Record two design Versions through the producer used by Almond."""
    store = AlmondStore(path)
    for name in ("Lobby.3dm", "Courtyard.3dm"):
        store.upsert_project_file(name)
    store.create_scene("로비 입구", file_name="Lobby.3dm")
    garden = store.create_scene("안뜰", file_name="Courtyard.3dm")
    survey = store.create_phase("기본 설계")
    review = store.create_phase("설계 검토")
    plan = store.create_plan(
        grounding="기존 입구 폭 1200mm",
        goal="입구의 동선과 개구부를 검토한다.",
        title="입구 설계",
        phase_id=survey["phase_id"],
        scene_ids=[garden["scene_id"]],
        file_name=["Lobby.3dm"],
    )
    store.create_plan(
        grounding="안뜰 배수 현황 확인",
        goal="안뜰을 검토한다.",
        title="안뜰 검토",
        phase_id=review["phase_id"],
        scene_ids=[garden["scene_id"]],
        file_name=["Courtyard.3dm"],
        previous_id=plan["plan_id"],
    )

    plan_id = plan["plan_id"]
    artifacts = PlanArtifacts(
        store,
        Path(path).parent,
        Path(path).with_name("rename.json"),
        lambda p: json.loads(p.read_text(encoding="utf-8")),
        lambda p, v: p.write_text(json.dumps(v), encoding="utf-8"),
    )
    artifacts.set_working(plan_id, mode="continue", feedback="기존 입구 검토", artifact_name="261211_entrance")
    store.edit_plan(
        plan_id,
        takeaways="기존 입구 유지",
        design_rationale="기존 보행 축 보존",
        output_refs=["drawings/old.pdf"],
    )
    artifacts.set_working(plan_id, mode="new_version", feedback="새 입구 검토")
    store.edit_plan(
        plan_id,
        takeaways="새 입구 확장",
        design_rationale="북측 개구부 확장",
        input_refs=["named view: Entrance"],
        output_refs=["file: drawings/new.pdf", "layout: A-101"],
    )
    with closing(sqlite3.connect(path)) as fixture, fixture:
        fixture.execute("ALTER TABLE plan_versions ADD COLUMN fixture_review_note TEXT")
        fixture.execute(
            "UPDATE plan_versions SET fixture_review_note=? WHERE plan_id=? AND version_no=2",
            ("현재 버전 추가 항목", plan_id),
        )
    return plan_id, survey["phase_id"], garden["scene_id"]


def add_version_display_sample(path, plan_id):
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.execute(
            """UPDATE plan_revisions SET snapshot_json=json_set(snapshot_json,
               '$.review_url', 'https://example.com/entrance', '$.snapshot_json', 'internal')
               WHERE plan_id=? AND (version_no, revision)=(SELECT p.version_no, v.revision
               FROM generation_plans p JOIN plan_versions v ON v.plan_id=p.plan_id AND v.version_no=p.version_no
               WHERE p.plan_id=?)""",
            (plan_id, plan_id),
        )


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
    plan, phase, _ = create_sample(database)
    add_version_display_sample(database, plan)
    with serve_database(database) as server:
        print(json.dumps({"url": server.url, "plan": plan, "phase": phase}), flush=True)
        sys.stdin.read()
