from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import sys
import threading

from rhinobeyond.plan.workspace import PlanArtifacts
from rhinobeyond.retrieval_store import RhinoBeyondStore
from dashboard.server import DashboardServer


def create_sample(path):
    """Record two design Versions through the producer used by RhinoBeyond."""
    store = RhinoBeyondStore(path)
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
    artifacts.set_working(plan_id, mode="start", feedback="기존 입구 검토", artifact_name="261211_entrance")
    store.edit_plan(
        plan_id,
        takeaways="기존 입구 유지",
        design_rationale="기존 보행 축 보존",
        output_refs=["drawings/old.pdf"],
    )
    artifacts.set_working(plan_id, mode="next_version")
    store.edit_plan(
        plan_id,
        takeaways="새 입구 확장",
        design_rationale="북측 개구부 확장",
        feedback="새 입구 검토",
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
    # Ensure legacy plan_revisions read-only fallback stays covered for older DBs.
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.execute("""
            CREATE TABLE IF NOT EXISTS plan_revisions (
                plan_id TEXT NOT NULL,
                version_no INTEGER NOT NULL,
                revision INTEGER NOT NULL,
                operation TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (plan_id, version_no, revision)
            )
        """)
        for vno in (1, 2):
            extra = {"review_url": "https://example.com/entrance", "snapshot_json": "internal"} if vno == 2 else {}
            snap = json.dumps({"plan_id": plan_id, "version_no": vno, "revision": 1, "file_name": ["Lobby.3dm"], **extra})
            writer.execute(
                "INSERT OR REPLACE INTO plan_revisions(plan_id, version_no, revision, operation, snapshot_json, created_at) "
                "VALUES (?, ?, 1, 'snapshot', ?, '2026-12-11T00:00+00:00')",
                (plan_id, vno, snap),
            )
        cols = {r[1] for r in writer.execute("PRAGMA table_info(plan_versions)")}
        if "revision" not in cols:
            writer.execute("ALTER TABLE plan_versions ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")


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
    project = Path(sys.argv[1]).parent
    database = project / "design" / "data" / Path(sys.argv[1]).name
    database.parent.mkdir(parents=True)
    plan, phase, _ = create_sample(database)
    store = RhinoBeyondStore(database)
    store.create_plan(title="A · 로비 검토", goal="로비 검토", grounding="현황", file_name=["Lobby.3dm"])
    parent = store.create_plan(title="전체 배치", goal="배치")["plan_id"]
    previous = store.create_plan(title="이전 설계", goal="이전")["plan_id"]
    source = store.create_plan(title="레벨 조사", goal="조사")["plan_id"]
    store.edit_plan(plan, parent_plan=[parent], previous_id=previous, depends_on=[source])
    store.create_plan(title="입구 상세", goal="상세", parent_plan=[plan])
    store.create_plan(title="피난 검토", goal="피난", depends_on=[plan])
    add_version_display_sample(database, plan)
    (database.parent / ".rhinobeyond" / "produced").mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE plan_versions SET input_refs_json=? WHERE plan_id=? AND version_no=2",
                   (json.dumps(["named view: Entrance", 'file: ".rhinobeyond/produced"']), plan))
    status = project / ".orchestrate" / "state.json"
    status.parent.mkdir()
    status.write_text(json.dumps({"buildings": {
        "yard": {"rhino_file": "C:/modeling/Courtyard.3dm", "plan_id": plan,
                 "plan_title": "안뜰 작업", "status": "AGY_RUNNING", "note": "안뜰 메모"},
        "hall": {"rhino_file": "C:/modeling/Lobby.3dm", "plan_id": plan,
                 "last_pdf_path": ".rhinobeyond/produced/로비_01.pdf",
                 "status": "SUBMITTED", "version_no": 2, "note": f"**로비 메모**\n{plan}",
                 "progress": [
                     {"wrapper": ["**입구 검토 지시**", "도면 전달"], "cli": ["폭 확인", "높이 미확인"]},
                     {"wrapper": ["높이 재검토 지시"], "cli": []},
                 ]},
    }}), encoding="utf8")
    with serve_database(database) as server:
        print(json.dumps({"url": server.url, "launch": server.prepare_launch().as_uri(), "plan": plan, "phase": phase}), flush=True)
        sys.stdin.read()
