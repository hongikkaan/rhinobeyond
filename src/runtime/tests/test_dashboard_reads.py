from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection
import json
import sqlite3
from urllib.parse import urlencode

import pytest

from dashboard.database import CELL_LIMIT, MAX_COLUMNS, Database
from dashboard_sample import add_loop_display_sample, create_sample, serve_database


def _request(server, path, *, headers=None, body=None):
    method = "GET" if body is None else "POST"
    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as connection:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, json.loads(response.read())


def test_dashboard_serves_only_the_current_file_to_an_authorized_client(tmp_path):
    first, second = tmp_path / "Current.sqlite3", tmp_path / "Reviewed.sqlite3"
    for path in (first, second):
        with closing(sqlite3.connect(path)) as writer, writer:
            writer.execute("CREATE TABLE notes(label TEXT)")
            writer.execute("INSERT INTO notes VALUES (?)", (path.stem,))
    missing = tmp_path / "Missing.sqlite3"
    original = first.read_bytes(), second.read_bytes()

    with serve_database(first) as server:
        authenticated = {"X-Dashboard-Token": server.token}
        route = "/api/rows?" + urlencode({"database": str(first), "table": "notes"})
        assert _request(server, route)[0] == HTTPStatus.FORBIDDEN
        for header, value in (("Host", "other.example"), ("Origin", "https://other.example")):
            assert _request(server, route, headers={**authenticated, header: value})[0] == HTTPStatus.FORBIDDEN
        assert _request(server, route, headers=authenticated)[1]["rows"] == [["Current"]]

        def open_db(path):
            return _request(server, "/api/open", headers=authenticated, body=json.dumps({"path": str(path)}))

        assert open_db(missing)[0] == HTTPStatus.BAD_REQUEST
        assert not missing.exists()
        assert _request(server, route, headers=authenticated)[1]["rows"] == [["Current"]]
        assert open_db(second)[0] == HTTPStatus.OK
        assert _request(server, route, headers=authenticated)[0] == HTTPStatus.CONFLICT
        updated = "/api/rows?" + urlencode({"database": str(second), "table": "notes"})
        assert _request(server, updated, headers=authenticated)[1]["rows"] == [["Reviewed"]]
        assert _request(server, "/api/rows", headers=authenticated, body="{}")[0] == HTTPStatus.NOT_FOUND

    assert (first.read_bytes(), second.read_bytes()) == original


def test_dashboard_filters_stored_context_and_keeps_previous_loop_evidence(tmp_path):
    path = tmp_path / "Design.sqlite3"
    plan, step, phase, scene = create_sample(path)
    add_loop_display_sample(path, plan)
    with closing(sqlite3.connect(path)) as writer, writer:
        # The producer copies Plan columns into revision JSON. A raw column is
        # not made public by that copy, and another revision is not a fallback.
        writer.execute("ALTER TABLE generation_plans ADD COLUMN internal_note TEXT")
        writer.execute("UPDATE generation_plans SET internal_note='private' WHERE plan_id=?", (plan,))
        writer.execute("""UPDATE generation_plan_revisions SET snapshot_json=json_set(snapshot_json,
                          '$.internal_note', 'private')
                          WHERE plan_id=? AND loop_no=1""", (plan,))
        writer.execute("""UPDATE generation_plan_revisions SET snapshot_json=json_set(snapshot_json,
                          '$.loop_artifact_dir', 'artifacts/live') WHERE plan_id=? AND (loop_no, revision)=
                          (SELECT loop_no, revision FROM generation_plans WHERE plan_id=?)""", (plan, plan))
        writer.execute("""INSERT INTO generation_plan_revisions
                          (plan_id, loop_no, revision, operation, created_at, snapshot_json)
                          SELECT plan_id, loop_no, revision+1, operation, created_at,
                          json_set(snapshot_json, '$.revision', revision+1, '$.review_url', 'wrong revision',
                                   '$.loop_artifact_dir', 'artifacts/wrong-revision')
                          FROM generation_plan_revisions WHERE plan_id=? AND (loop_no, revision)=
                          (SELECT loop_no, revision FROM generation_plans WHERE plan_id=?)""", (plan, plan))
    original = path.read_bytes()

    with serve_database(path) as server:
        def request_domain(route, **options):
            query = urlencode({"database": str(path), **options})
            return _request(server, f"/api/{route}?{query}", headers={"X-Dashboard-Token": server.token})

        status, body = request_domain("domain", view="tasks", file="Courtyard.3dm", phase=phase, scene=scene)
        assert status == HTTPStatus.OK
        assert [group["id"] for group in body["groups"]] == [plan]
        task = body["groups"][0]
        assert task["loop_no"] == 2
        assert task["loop_artifact_dir"] == "artifacts/live"
        assert task["file_names"] == ["Courtyard.3dm", "Lobby.3dm"]
        assert task["assigned_file_names"] == ["Lobby.3dm"]
        assert task["context_file_names"] == ["Courtyard.3dm"]
        assert task["steps"][0]["takeaways"] == "새 입구 확장"
        assert task["steps"][0]["input_refs"] == ["named view: Entrance"]
        assert task["steps"][0]["output_refs"] == ["file: drawings/new.pdf", "layout: A-101"]
        assert "fixture_review_note" not in task["steps"][0]
        assert "output_refs_json" not in task["steps"][0]

        status, body = request_domain("domain", view="files", focus="Lobby.3dm")
        assert status == HTTPStatus.OK
        assert [(item["id"], item["file_relation"]) for item in body["groups"][0]["tasks"]] == [(plan, "assigned")]
        status, body = request_domain("domain", view="files", focus="Courtyard.3dm")
        assert status == HTTPStatus.OK
        matches = {item["id"]: item["file_relation"] for item in body["groups"][0]["plan_outline"]["items"]}
        assert matches[plan] == "context"

        status, body = request_domain("domain-options", file="Courtyard.3dm", phase=phase)
        assert status == HTTPStatus.OK
        assert [(item["id"], item["file_relation"]) for item in body["tasks"]] == [(plan, "context")]

        status, body = request_domain("domain-detail", view="tasks", id=plan, loop_no=2)
        assert status == HTTPStatus.OK
        current_fields = body["fields"]
        assert current_fields["loop_artifact_dir"] == "artifacts/live"
        assert current_fields["review_url"] == "https://example.com/entrance"
        assert current_fields["artifact_refs"] == []
        assert not {"snapshot_json", "artifact_refs_json", "internal_note", "file_name", "status"} & current_fields.keys()
        status, focused = request_domain("domain", view="tasks", focus=plan)
        assert status == HTTPStatus.OK
        assert focused["groups"][0]["detail_fields"] == current_fields

        status, historical = request_domain("domain", view="tasks", focus=plan, loop_no=1)
        assert status == HTTPStatus.OK
        past_task = historical["groups"][0]
        assert past_task["steps"][0]["output_refs"] == ["drawings/old.pdf"]
        status, body = request_domain("domain-detail", view="tasks", id=plan, loop_no=1)
        assert status == HTTPStatus.OK
        assert past_task["detail_fields"] == body["fields"]
        assert past_task["detail_fields"]["feedback"] == "기존 입구 검토"
        assert past_task["detail_fields"]["file_name"] == ["Lobby.3dm"]
        assert past_task["detail_fields"]["loop_created_at"] is None
        assert not {"review_url", "internal_note"} & past_task["detail_fields"].keys()

        status, partial = request_domain("domain", view="tasks", focus=plan, loop_no=0)
        assert status == HTTPStatus.OK
        assert partial["groups"][0]["history"] == "partial"
        assert partial["groups"][0]["detail_fields"] == {"plan_id": plan}

        status, body = request_domain("domain-detail", view="steps", id=step, parent=plan, loop_no=2)
        assert status == HTTPStatus.OK
        assert body["fields"]["input_refs"] == ["named view: Entrance"]
        assert body["fields"]["output_refs"] == ["file: drawings/new.pdf", "layout: A-101"]
        assert not {"input_refs_json", "output_refs_json", "fixture_review_note"} & body["fields"].keys()

        status, body = request_domain("domain-detail", view="steps", id=step, parent=plan, loop_no=1)
        assert status == HTTPStatus.OK
        assert body["loop_no"] == 1
        assert body["fields"]["takeaways"] == "기존 입구 유지"
        assert body["fields"]["output_refs"] == ["drawings/old.pdf"]
        assert "fixture_review_note" not in body["fields"]
        assert "output_refs_json" not in body["fields"]

    assert path.read_bytes() == original


@pytest.mark.parametrize(
    ("revision_affinity", "snapshot_revision", "directory"),
    [("INTEGER", 31, "selected-path"), ("TEXT", 31, "selected-path"), ("TEXT", "31", None)],
    ids=["integer-revision", "text-revision-with-json-number", "text-revision-with-json-string"],
)
def test_dashboard_honors_bound_revision(tmp_path, revision_affinity, snapshot_revision, directory):
    path = tmp_path / "Explicit.sqlite3"
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.executescript(f"""
            CREATE TABLE generation_plans (plan_id TEXT PRIMARY KEY, title TEXT, loop_no INTEGER, revision INTEGER);
            INSERT INTO generation_plans VALUES ('p1', 'Current plan', 2, 31);
            CREATE TABLE generation_plan_revisions (
                plan_id TEXT, loop_no INTEGER, revision {revision_affinity}, snapshot_json TEXT);
            INSERT INTO generation_plan_revisions VALUES
                ('p1', 2, 32, '{{"plan_id":"p1","loop_no":2,"loop_artifact_dir":"newer-path"}}');
        """)
        snapshot = {"plan_id": "p1", "loop_no": 2, "revision": snapshot_revision, "loop_artifact_dir": "selected-path"}
        writer.execute("INSERT INTO generation_plan_revisions VALUES ('p1', 2, 31, ?)", (json.dumps(snapshot),))

    original = path.read_bytes()
    with serve_database(path) as server:
        headers = {"X-Dashboard-Token": server.token}
        query = urlencode({"database": str(path), "view": "tasks"})

        def task_at(suffix):
            status, body = _request(server, f"/api/domain?{query}{suffix}", headers=headers)
            assert status == HTTPStatus.OK
            task, = body["groups"]
            assert task["revision"] == 31
            assert task["loop_artifact_dir"] == directory
            return task

        task_at("")
        task = task_at("&focus=p1&loop_no=2")
        status, body = _request(server, f"/api/domain-detail?{query}&id=p1&loop_no=2", headers=headers)
        assert status == HTTPStatus.OK
        expected = {"plan_id": "p1"}
        if directory is not None:
            expected["loop_artifact_dir"] = directory
        assert task["detail_fields"] == body["fields"] == expected
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    ("leading_fields", "stored_path", "directory", "raw_owner", "loop_affinity", "snapshot_loop"),
    [
        (MAX_COLUMNS - 2, "legacy-current", "legacy-current", None, "INTEGER", None),
        (MAX_COLUMNS - 1, "legacy-current", None, None, "INTEGER", None),
        (MAX_COLUMNS - 2, "a" * CELL_LIMIT, "a" * CELL_LIMIT, None, "INTEGER", None),
        (MAX_COLUMNS - 2, "a" * CELL_LIMIT + "b",
         {"kind": "text", "value": "a" * CELL_LIMIT, "characters": CELL_LIMIT + 1, "truncated": True},
         None, "INTEGER", None),
        (0, "snapshot-path", "snapshot-path", "generation_plans", "INTEGER", None),
        (0, "snapshot-path", "snapshot-path", "generation_plan_loops", "INTEGER", None),
        (0, None, None, "generation_plan_loops", "INTEGER", None),
        (0, "snapshot-path", "snapshot-path", None, "INTEGER", 2),
        (0, "snapshot-path", "snapshot-path", None, "TEXT", 2),
        (0, "snapshot-path", "older-revision", None, "TEXT", "2"),
        (0, "snapshot-path", "snapshot-path", None, "TEXT", None),
    ],
    ids=["at-field-limit", "past-field-limit", "at-cell-limit", "past-cell-limit",
         "raw-plan-column", "raw-loop-column", "raw-loop-column-without-saved-path",
         "integer-loop", "text-loop-with-json-number", "text-loop-with-json-string", "text-loop-without-json-key"],
)
def test_dashboard_reads_legacy_loop_directory(
    tmp_path, leading_fields, stored_path, directory, raw_owner, loop_affinity, snapshot_loop
):
    path = tmp_path / "Legacy.sqlite3"
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.executescript(f"""
            CREATE TABLE generation_plans (plan_id TEXT PRIMARY KEY, title TEXT, loop_no INTEGER);
            INSERT INTO generation_plans VALUES ('p1', 'Old plan', 2);
            CREATE TABLE generation_plan_loops (plan_id TEXT, loop_no INTEGER);
            INSERT INTO generation_plan_loops VALUES ('p1', 2);
            CREATE TABLE generation_plan_revisions (
                plan_id TEXT, loop_no {loop_affinity}, revision INTEGER, snapshot_json TEXT);
            INSERT INTO generation_plan_revisions VALUES
                ('p1', 1, 40, '{{"plan_id":"p1","loop_artifact_dir":"other-loop"}}'),
                ('p1', 2, 30, '{{"plan_id":"p1","loop_artifact_dir":"older-revision"}}'),
                ('p1', 2, 32, '{{"plan_id":"p1","loop_no":1,"loop_artifact_dir":"wrong-loop"}}'),
                ('p1', 2, 33, '{{invalid-json'),
                ('p2', 2, 41, '{{"plan_id":"p2","loop_artifact_dir":"other-plan"}}');
        """)
        if raw_owner is not None:
            writer.execute(f"ALTER TABLE {raw_owner} ADD COLUMN loop_artifact_dir TEXT")
            writer.execute(f"UPDATE {raw_owner} SET loop_artifact_dir='raw-disallowed'")
        snapshot = {
            "plan_id": "p1", "steps": [], "read_only": True,
            **{f"field_{i}": i for i in range(leading_fields)},
        }
        if snapshot_loop is not None:
            snapshot["loop_no"] = snapshot_loop
        if stored_path is not None:
            snapshot["loop_artifact_dir"] = stored_path
        writer.execute("INSERT INTO generation_plan_revisions VALUES ('p1', 2, 31, ?)", (json.dumps(snapshot),))
    original = path.read_bytes()
    with serve_database(path) as server:
        headers = {"X-Dashboard-Token": server.token}
        query = urlencode({"database": str(path), "view": "tasks"})

        def task_at(suffix):
            status, body = _request(server, f"/api/domain?{query}{suffix}", headers=headers)
            assert status == HTTPStatus.OK
            task, = body["groups"]
            assert task["loop_artifact_dir"] == directory
            assert task["revision"] is None
            return task

        task_at("")
        task = task_at("&focus=p1&loop_no=2")
        status, body = _request(server, f"/api/domain-detail?{query}&id=p1&loop_no=2", headers=headers)
        assert status == HTTPStatus.OK
        expected = {"plan_id": "p1"}
        if directory is not None:
            expected["loop_artifact_dir"] = directory
        assert task["detail_fields"] == body["fields"] == expected
    assert path.read_bytes() == original


def test_dashboard_reads_feedback_from_partial_loop(tmp_path):
    path = tmp_path / "Partial.sqlite3"
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.executescript("""
            CREATE TABLE generation_plans (plan_id TEXT PRIMARY KEY, title TEXT, loop_no INTEGER);
            INSERT INTO generation_plans VALUES ('p1', 'Current plan', 7);
            CREATE TABLE generation_plan_loops (plan_id TEXT, loop_no INTEGER, feedback TEXT);
            INSERT INTO generation_plan_loops VALUES
                ('p1', 1, 'saved partial'), ('p1', 2, 'shadowed by null'),
                ('p1', 3, 'shadowed by empty'), ('p1', 4, 'shadowed by snapshot'),
                ('p1', 5, 'not in complete snapshot'), ('p1', 6, 'shadowed past display limit'),
                ('p1', 7, 'current feedback');
            CREATE TABLE generation_plan_revisions (plan_id TEXT, loop_no INTEGER, revision INTEGER, snapshot_json TEXT);
            INSERT INTO generation_plan_revisions VALUES
                ('p1', 1, 2, '{"plan_id":"p1","feedback":"old revision"}'),
                ('p1', 1, 3, '{"plan_id":"p1"}'),
                ('p1', 2, 4, '{"plan_id":"p1","feedback":null}'),
                ('p1', 3, 5, '{"plan_id":"p1","feedback":""}'),
                ('p1', 4, 6, '{"plan_id":"p1","feedback":"saved snapshot"}'),
                ('p1', 5, 7, '{"plan_id":"p1","goal":"done","status":"done","steps":[]}');
        """)
        hidden = {"plan_id": "p1", **{f"field_{i}": i for i in range(MAX_COLUMNS)}, "feedback": None}
        writer.execute("INSERT INTO generation_plan_revisions VALUES ('p1', 6, 8, ?)", (json.dumps(hidden),))
    original = path.read_bytes()
    with serve_database(path) as server:
        headers = {"X-Dashboard-Token": server.token}
        query = urlencode({"database": str(path), "view": "tasks"})

        def read_loop(number):
            status, body = _request(server, f"/api/domain?{query}&focus=p1&loop_no={number}", headers=headers)
            assert status == HTTPStatus.OK
            task, = body["groups"]
            status, detail = _request(server, f"/api/domain-detail?{query}&id=p1&loop_no={number}", headers=headers)
            assert status == HTTPStatus.OK
            assert task["loop_no"] == number
            assert task["detail_fields"] == detail["fields"]
            assert task.get("history") == detail.get("history")
            return task

        for number, feedback in enumerate(("saved partial", None, "", "saved snapshot"), start=1):
            task = read_loop(number)
            assert task["history"] == "partial"
            assert task["feedback"] == task["detail_fields"]["feedback"] == feedback

        complete = read_loop(5)
        assert complete["history"] == "snapshot"
        assert complete["feedback"] is None
        assert "feedback" not in complete["detail_fields"]

        limited = read_loop(6)
        assert limited["history"] == "partial"
        assert limited["feedback"] is None
        assert "feedback" not in limited["detail_fields"]

        current = read_loop(7)
        assert "history" not in current
        assert current["feedback"] == current["detail_fields"]["feedback"] == "current feedback"
    assert path.read_bytes() == original


@pytest.mark.parametrize("plan_files", [False, True], ids=["legacy-phase-files", "direct-plan-files"])
def test_dashboard_reads_file_membership_from_the_stored_contract(tmp_path, plan_files):
    path = tmp_path / "Design.sqlite3"
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.executescript("""
            CREATE TABLE project_files (file_name TEXT PRIMARY KEY);
            INSERT INTO project_files VALUES ('Design.3dm'), ('Survey.3dm');
            CREATE TABLE generation_phases (phase_id TEXT PRIMARY KEY, name TEXT);
            INSERT INTO generation_phases VALUES ('review', 'Review');
            CREATE TABLE generation_phase_files (phase_id TEXT, file_name TEXT, position INTEGER);
            INSERT INTO generation_phase_files VALUES ('review', 'Design.3dm', 0);
            CREATE TABLE generation_plans (plan_id TEXT PRIMARY KEY, title TEXT, phase_id TEXT);
            INSERT INTO generation_plans VALUES ('a', 'A', 'review'), ('b', 'B', 'review'), ('c', 'C', NULL);
            CREATE TABLE scenes (scene_id TEXT PRIMARY KEY, name TEXT, file_name TEXT);
            INSERT INTO scenes VALUES ('survey', 'Survey', 'Survey.3dm');
            CREATE TABLE generation_plan_scenes (plan_id TEXT, scene_id TEXT);
            INSERT INTO generation_plan_scenes VALUES ('b', 'survey');
        """)
        if plan_files:
            writer.executescript("""
                CREATE TABLE generation_plan_files (plan_id TEXT, file_name TEXT, position INTEGER);
                INSERT INTO generation_plan_files VALUES
                    ('a', 'Design.3dm', 0), ('c', 'Survey.3dm', 0), ('c', 'Design.3dm', 1);
            """)
    dashboard = Database(path)
    original = path.read_bytes()

    file_view = dashboard.domain_page("files", focus="Design.3dm")["groups"][0]
    expected = ["a", "c"] if plan_files else ["a", "b"]
    assert [task["id"] for task in file_view["tasks"]] == expected
    assert {task["file_relation"] for task in file_view["tasks"]} == {"assigned" if plan_files else "legacy_phase"}
    assert [phase["id"] for phase in file_view["phases"]] == ["review"]
    task_view = dashboard.domain_page("tasks", file="Design.3dm")["groups"]
    assert [task["id"] for task in task_view] == expected
    assert all("detail_fields" not in task for task in task_view)
    assert task_view[1]["file_names"] == ["Design.3dm", "Survey.3dm"]
    assert task_view[1]["assigned_file_names"] == (["Survey.3dm", "Design.3dm"] if plan_files else [])
    assert task_view[1]["legacy_phase_file_names"] == ([] if plan_files else ["Design.3dm"])
    phase_view = dashboard.domain_page("phases", file="Design.3dm")["groups"]
    assert [item["id"] for item in phase_view] == (["review", None] if plan_files else ["review"])
    assert [task["plan_id"] for task in phase_view[0]["tasks"]] == (["a"] if plan_files else ["a", "b"])
    unassigned = dashboard.domain_page("tasks", focus="b", file="Survey.3dm")["groups"][0]
    assert unassigned["assigned_file_names"] == []
    assert unassigned["context_file_names"] == ["Survey.3dm"]
    assert path.read_bytes() == original


def test_dashboard_reads_committed_wal_without_writing_or_disturbing_the_writer(tmp_path):
    path = tmp_path / "Project.sqlite3"
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE notes(label TEXT)")
        writer.execute("INSERT INTO notes VALUES ('committed')")
        writer.commit()
        writer.execute("INSERT INTO notes VALUES ('pending')")
        dashboard = Database(path)

        assert dashboard.rows("notes")["rows"] == [["committed"]]
        with dashboard.connect() as reader:
            for sql in ("INSERT INTO notes VALUES ('dashboard change')", "DROP TABLE notes"):
                with pytest.raises(sqlite3.OperationalError) as rejected:
                    reader.execute(sql)
                assert rejected.value.sqlite_errorcode == sqlite3.SQLITE_READONLY
        assert writer.in_transaction
        writer.commit()
        assert dashboard.rows("notes", sort="label")["rows"] == [["committed"], ["pending"]]


def test_dashboard_domain_detail_does_not_publish_raw_columns(tmp_path):
    path = tmp_path / "Legacy.sqlite3"
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.executescript("""
            CREATE TABLE scenes (scene_id TEXT, name TEXT, description TEXT, private_marker TEXT);
            INSERT INTO scenes VALUES ('s1', 'Lobby', 'Public description', 'Never display');
        """)
    with serve_database(path) as server:
        query = urlencode({"database": str(path), "view": "scenes", "id": "s1"})
        status, body = _request(server, "/api/domain-detail?" + query,
                                headers={"X-Dashboard-Token": server.token})
        assert status == HTTPStatus.OK
        assert body["fields"]["description"] == "Public description"
        assert "Never display" not in json.dumps(body)
