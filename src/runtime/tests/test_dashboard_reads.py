from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection
import json
import sqlite3
import sys
import threading
from urllib.parse import urlencode

def test_dashboard_does_not_replace_an_unmanaged_listener():
    from dashboard.server import DashboardServer, _start_server

    with serve_database(None) as existing:
        with pytest.raises(OSError):
            DashboardServer(port=existing.server_port)
        with pytest.raises(OSError):
            _start_server(None, existing.server_port)
        assert _request(existing, "/api/schema", headers={"X-Dashboard-Token": existing.token})[0] == 200


def test_standalone_replaces_previous_run_at_the_same_address(tmp_path):
    if sys.platform != "win32":
        pytest.skip("Windows standalone launcher")
    from dashboard.server import DashboardServer, _serve, _start_server

    with DashboardServer() as probe:
        port = probe.server_port
    previous = _start_server(None, port)
    launch = previous.prepare_launch()

    def run():
        with previous:
            _serve(previous)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    headers = {"X-Dashboard-Token": previous.token}
    with pytest.raises(FileNotFoundError):
        _start_server(tmp_path / "missing.db", port)
    assert _request(previous, "/api/schema", headers=headers)[0] == 200
    with _start_server(None, port) as fresh:
        worker.join(2)
        assert not worker.is_alive() and not launch.exists()
        assert fresh.origin == previous.origin
        assert fresh.token != previous.token
        assert fresh.origin in fresh.prepare_launch().read_text(encoding="utf-8")


def test_tab_sharing_is_scoped_to_one_standalone_run():
    with serve_database(None) as first, serve_database(None) as second:
        assert first.tab_channel is None
        first.prepare_launch()
        second.prepare_launch()
        assert first.tab_channel != second.tab_channel
        assert _request(second, "/api/schema", headers={"X-Dashboard-Token": first.token})[0] == 403


def test_standalone_launch_is_single_use_and_keeps_api_authentication():
    with serve_database(None) as server:
        page = server.prepare_launch()
        assert server.token not in page.read_text(encoding="utf-8")
        headers = {"Origin": "null", "Content-Type": "application/x-www-form-urlencoded"}
        body = urlencode({"launch": server.launch_code})
        for key, value in (("Host", "other.example"), ("Origin", "https://other.example")):
            assert _request(server, "/", headers={**headers, key: value}, body=body)[0] == 403
        assert _request(server, "/", headers=headers, body=body[::-1])[0] == 403
        with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
            conn.request("POST", "/", body=body, headers=headers)
            response = conn.getresponse()
            assert response.status == 200 and server.token.encode() in response.read()
        assert not page.exists()
        with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
            conn.request("GET", "/")
            public = conn.getresponse().read()
            assert server.tab_channel.encode() in public
            assert server.token.encode() not in public
            assert server.launch_code is None
        assert _request(server, "/", headers=headers, body=body)[0] == 403
        assert _request(server, "/api/schema")[0] == 403


import pytest

from dashboard.database import CELL_LIMIT, MAX_COLUMNS, Database
from dashboard_sample import add_version_display_sample, create_sample, serve_database


def _request(server, path, *, headers=None, body=None):
    method = "GET" if body is None else "POST"
    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as connection:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, json.loads(response.read())


def test_dashboard_project_status_tracks_the_selected_project(tmp_path):
    path = tmp_path / "01_Design" / ".rhinobeyond" / "scene.sqlite3"
    path.parent.mkdir(parents=True)
    plan, _, _ = create_sample(path)
    original = path.read_bytes()
    status = tmp_path / ".orchestrate" / "status.json"
    status.parent.mkdir()
    with serve_database(path) as server:
        headers = {"X-Dashboard-Token": server.token}
        query = "?" + urlencode({"database": str(path)})
        route = "/api/project-status" + query
        assert _request(server, route)[0] == HTTPStatus.FORBIDDEN
        assert _request(server, "/api/project-status?database=old", headers=headers)[0] == HTTPStatus.CONFLICT
        assert str(status.parent) in _request(server, route, headers=headers)[1]["message"]
        assert not status.exists()
        fallback = tmp_path / "orchestrate" / "status.json"
        fallback.parent.mkdir()
        record = {"files": {"Lobby.3dm": {"last_plan_id": plan}}}
        fallback.write_text(json.dumps(record), encoding="utf-8")
        assert _request(server, route, headers=headers)[1] == {"status": record, "source": "orchestrate/status.json"}
        for invalid in (b"{", b"null", b" " * 1_048_577):
            status.write_bytes(invalid)
            assert "message" in _request(server, route, headers=headers)[1]
        status.write_text(json.dumps(record), encoding="utf-8-sig")
        assert _request(server, route, headers=headers)[1] == {"status": record, "source": "status.json"}
        state = {"buildings": {"museum": {"rhino_file": "C:/modeling/미술관.3dm", "plan_id": plan}}}
        status.with_name("state.json").write_text(json.dumps(state), encoding="utf8")
        assert _request(server, route, headers=headers)[1] == {"status": state, "source": "state.json"}
        assert not _request(server, "/api/domain-options" + query, headers=headers)[1]["tasks"]
        assert not _request(server, "/api/domain" + query + "&view=tasks", headers=headers)[1]["groups"]
    assert path.read_bytes() == original


def test_dashboard_serves_only_the_current_file_to_an_authorized_client(tmp_path, monkeypatch):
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

        monkeypatch.setattr("dashboard.server.pick_database_file", lambda: None)
        assert _request(server, "/api/pick", headers=authenticated, body="{}") == (200, {"cancelled": True})
        assert _request(server, route, headers=authenticated)[1]["rows"] == [["Current"]]
        assert open_db(missing)[0] == HTTPStatus.BAD_REQUEST
        assert not missing.exists()
        assert _request(server, route, headers=authenticated)[1]["rows"] == [["Current"]]
        assert open_db(second)[0] == HTTPStatus.OK
        assert _request(server, route, headers=authenticated)[0] == HTTPStatus.CONFLICT
        stale = json.dumps({"action": "copy", "database": str(first), "path": "old.pdf"})
        assert _request(server, "/api/open-artifact", headers=authenticated, body=stale)[0] == HTTPStatus.CONFLICT
        updated = "/api/rows?" + urlencode({"database": str(second), "table": "notes"})
        assert _request(server, updated, headers=authenticated)[1]["rows"] == [["Reviewed"]]
        assert _request(server, "/api/rows", headers=authenticated, body="{}")[0] == HTTPStatus.NOT_FOUND

    assert (first.read_bytes(), second.read_bytes()) == original


def test_dashboard_filters_stored_context_and_keeps_previous_version_evidence(tmp_path):
    path = tmp_path / "Design.sqlite3"
    plan, phase, scene = create_sample(path)
    add_version_display_sample(path, plan)
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.execute("ALTER TABLE generation_plans ADD COLUMN internal_note TEXT")
        writer.execute("UPDATE generation_plans SET internal_note='private' WHERE plan_id=?", (plan,))
        writer.execute(
            """UPDATE plan_revisions SET snapshot_json=json_set(snapshot_json, '$.internal_note', 'private')
               WHERE plan_id=? AND version_no=1""",
            (plan,),
        )
        writer.execute(
            """INSERT INTO plan_revisions
               (plan_id, version_no, revision, operation, created_at, snapshot_json)
               SELECT r.plan_id, r.version_no, r.revision+1, r.operation, r.created_at,
               json_set(r.snapshot_json, '$.revision', r.revision+1, '$.review_url', 'wrong revision')
               FROM plan_revisions r
               JOIN generation_plans p ON p.plan_id=r.plan_id AND p.version_no=r.version_no
               JOIN plan_versions v ON v.plan_id=p.plan_id AND v.version_no=p.version_no AND v.revision=r.revision
               WHERE r.plan_id=?""",
            (plan,),
        )
    original = path.read_bytes()

    with serve_database(path) as server:
        def request_domain(route, **options):
            query = urlencode({"database": str(path), **options})
            return _request(server, f"/api/{route}?{query}", headers={"X-Dashboard-Token": server.token})

        status, body = request_domain("domain", view="tasks", file="Courtyard.3dm", phase=phase, scene=scene)
        assert status == HTTPStatus.OK and body["groups"] == []
        status, body = request_domain("domain", view="tasks", file="Lobby.3dm", phase=phase, scene=scene)
        assert status == HTTPStatus.OK
        assert [group["id"] for group in body["groups"]] == [plan]
        task = body["groups"][0]
        assert task["version_no"] == 2
        assert task["version_numbers"] == [1, 2]
        with closing(sqlite3.connect(path)) as reader:
            lobby_file_id = reader.execute(
                "SELECT file_id FROM project_files WHERE file_name='Lobby.3dm'"
            ).fetchone()[0]
        expected_artifact_dir = f".rhinobeyond/produced/{lobby_file_id}/261211_entrance/02"
        assert task["artifact_dir"] == expected_artifact_dir
        assert task["file_names"] == ["Lobby.3dm"]
        assert task["assigned_file_names"] == ["Lobby.3dm"]
        assert task["context_file_names"] == ["Courtyard.3dm"]
        assert task["grounding"] == "기존 입구 폭 1200mm"
        assert task["goal"] == "입구의 동선과 개구부를 검토한다."
        assert task["takeaways"] == "새 입구 확장"
        assert task["design_rationale"] == "북측 개구부 확장"
        assert task["input_refs"] == ["named view: Entrance"]
        assert task["output_refs"] == ["file: drawings/new.pdf", "layout: A-101"]
        assert "fixture_review_note" not in task
        assert "output_refs_json" not in task

        status, body = request_domain("domain", view="files", focus="Lobby.3dm")
        assert status == HTTPStatus.OK
        assert [(item["id"], item["file_relation"]) for item in body["groups"][0]["tasks"]] == [(plan, "assigned")]
        status, body = request_domain("domain", view="files", focus="Courtyard.3dm")
        assert status == HTTPStatus.OK
        matches = {item["id"]: item["file_relation"] for item in body["groups"][0]["plan_outline"]["items"]}
        assert plan not in matches

        status, body = request_domain("domain-options", file="Courtyard.3dm", phase=phase)
        assert status == HTTPStatus.OK
        assert body["tasks"] == []
        assert body["has_execution_history"] is True

        status, body = request_domain("domain-detail", view="tasks", id=plan, version_no=2)
        assert status == HTTPStatus.OK
        current_fields = body["fields"]
        assert current_fields["artifact_dir"] == expected_artifact_dir
        assert current_fields["review_url"] == "https://example.com/entrance"
        assert current_fields["artifact_refs"] == []
        assert not {"snapshot_json", "artifact_refs_json", "internal_note", "file_name", "status"} & current_fields.keys()
        status, focused = request_domain("domain", view="tasks", focus=plan)
        assert status == HTTPStatus.OK
        assert focused["groups"][0]["detail_fields"] == current_fields

        status, historical = request_domain("domain", view="tasks", focus=plan, version_no=1)
        assert status == HTTPStatus.OK
        past_task = historical["groups"][0]
        assert past_task["version_no"] == 1
        assert past_task["takeaways"] == "기존 입구 유지"
        assert past_task["output_refs"] == ["drawings/old.pdf"]
        status, body = request_domain("domain-detail", view="tasks", id=plan, version_no=1)
        assert status == HTTPStatus.OK
        assert past_task["detail_fields"] == body["fields"]
        assert past_task["detail_fields"]["feedback"] == "기존 입구 검토"
        assert past_task["detail_fields"]["file_name"] == ["Lobby.3dm"]
        assert not {"review_url", "internal_note"} & past_task["detail_fields"].keys()

        # Steps view is removed.
        status, err = request_domain("domain", view="steps")
        assert status == HTTPStatus.BAD_REQUEST

    assert path.read_bytes() == original


def test_dashboard_reads_file_membership_from_the_stored_contract(tmp_path):
    path = tmp_path / "Design.sqlite3"
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.executescript("""
            CREATE TABLE project_files (file_name TEXT PRIMARY KEY);
            INSERT INTO project_files VALUES ('Design.3dm'), ('Survey.3dm');
            CREATE TABLE generation_phases (phase_id TEXT PRIMARY KEY, name TEXT);
            INSERT INTO generation_phases VALUES ('review', 'Review');
            CREATE TABLE generation_plans (plan_id TEXT PRIMARY KEY, title TEXT, phase_id TEXT, version_no INTEGER DEFAULT 1);
            INSERT INTO generation_plans VALUES ('a', 'A', 'review', 1), ('b', 'B', 'review', 1), ('c', 'C', NULL, 1);
            ALTER TABLE generation_plans ADD COLUMN parent_plan_json TEXT;
            UPDATE generation_plans SET parent_plan_json='["a"]' WHERE plan_id IN ('b','c');
            CREATE TABLE plan_versions (plan_id TEXT, version_no INTEGER, status TEXT, grounding TEXT, goal TEXT,
                takeaways TEXT, design_rationale TEXT, input_refs_json TEXT, output_refs_json TEXT,
                artifact_refs_json TEXT, artifact_dir TEXT, feedback TEXT, revision INTEGER, created_at TEXT, updated_at TEXT);
            INSERT INTO plan_versions VALUES
                ('a', 1, 'pending', '', 'G', '', '', '[]', '[]', '[]', '', '', 1, '', ''),
                ('b', 1, 'pending', '', 'G', '', '', '[]', '[]', '[]', '', '', 1, '', ''),
                ('c', 1, 'pending', '', 'G', '', '', '[]', '[]', '[]', '', '', 1, '', '');
            CREATE TABLE scenes (scene_id TEXT PRIMARY KEY, name TEXT, file_name TEXT);
            INSERT INTO scenes VALUES ('survey', 'Survey', 'Survey.3dm');
            CREATE TABLE generation_plan_scenes (plan_id TEXT, scene_id TEXT);
            INSERT INTO generation_plan_scenes VALUES ('b', 'survey');
            CREATE TABLE generation_plan_files (plan_id TEXT, file_name TEXT, position INTEGER);
            INSERT INTO generation_plan_files VALUES
                ('a', 'Design.3dm', 0), ('c', 'Survey.3dm', 0), ('c', 'Design.3dm', 1);
        """)
    dashboard = Database(path)
    original = path.read_bytes()

    file_view = dashboard.domain_page("files", focus="Design.3dm")["groups"][0]
    assert [task["id"] for task in file_view["tasks"]] == ["a", "c"]
    assert [(item["id"], item["parents"]) for item in file_view["plan_outline"]["items"]] == [("a", []), ("c", ["a"])]
    assert {task["file_relation"] for task in file_view["tasks"]} == {"assigned"}
    assert [phase["id"] for phase in file_view["phases"]] == ["review"]
    task_view = dashboard.domain_page("tasks", file="Design.3dm")["groups"]
    assert [task["id"] for task in task_view] == ["a", "c"]
    assert all("detail_fields" not in task for task in task_view)
    assert all(task["completed_summary"] == "" for task in task_view)
    assert dashboard.domain_detail("tasks", "a")["fields"]["completed_summary"] == ""
    assert task_view[1]["file_names"] == ["Design.3dm", "Survey.3dm"]
    assert task_view[1]["assigned_file_names"] == ["Survey.3dm", "Design.3dm"]
    phase_view = dashboard.domain_page("phases", file="Design.3dm")["groups"]
    assert [item["id"] for item in phase_view] == ["review", None]
    assert [task["plan_id"] for task in phase_view[0]["tasks"]] == ["a"]
    assert dashboard.domain_page("tasks", focus="b", file="Survey.3dm")["groups"] == []
    unassigned = dashboard.domain_page("tasks", focus="b")["groups"][0]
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
        status, body = _request(server, "/api/domain-detail?" + query, headers={"X-Dashboard-Token": server.token})
        assert status == HTTPStatus.OK
        assert body["fields"]["description"] == "Public description"
        assert "Never display" not in json.dumps(body)


def test_dashboard_exposes_completed_summary_and_accepts_file_query_route(tmp_path):
    path = tmp_path / "Design.sqlite3"
    plan, _, _ = create_sample(path)
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.execute(
            "UPDATE generation_plans SET completed_summary=? WHERE plan_id=?",
            ("최종 입구 폭 1500mm 확정 및 검토 도면 제출", plan),
        )
    original = path.read_bytes()

    with serve_database(path) as server:
        with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as connection:
            connection.request("GET", "/?file=Lobby.3dm")
            response = connection.getresponse()
            assert response.status == HTTPStatus.OK
            html = response.read()
            assert b"/domain.js" in html

        headers = {"X-Dashboard-Token": server.token}
        status, schema = _request(server, "/api/schema", headers=headers)
        assert status == HTTPStatus.OK
        body_specs = {spec["key"]: spec for spec in schema["display"]["views"]["tasks"]["body"]}
        assert body_specs["completed_summary"]["label"] == "완료한 내용"

        query = urlencode({"database": str(path), "view": "tasks", "focus": plan})
        status, page = _request(server, "/api/domain?" + query, headers=headers)
        assert status == HTTPStatus.OK
        assert page["groups"][0]["completed_summary"] == "최종 입구 폭 1500mm 확정 및 검토 도면 제출"
        assert page["groups"][0]["detail_fields"]["completed_summary"] == "최종 입구 폭 1500mm 확정 및 검토 도면 제출"

        status, detail = _request(server, "/api/domain-detail?" + urlencode({"database": str(path), "view": "tasks", "id": plan}), headers=headers)
        assert status == HTTPStatus.OK
        assert detail["fields"]["completed_summary"] == "최종 입구 폭 1500mm 확정 및 검토 도면 제출"

        status, searched = _request(
            server,
            "/api/domain?" + urlencode({"database": str(path), "view": "tasks", "file": "Lobby.3dm", "search": "1500mm 확정"}),
            headers=headers,
        )
        assert status == HTTPStatus.OK
        assert [g["id"] for g in searched["groups"]] == [plan]

    assert path.read_bytes() == original


def test_exclusive_lock_and_compatibility_view_survive_reads(tmp_path):
    path = tmp_path / "locked.db"
    with closing(sqlite3.connect(path)) as writer:
        writer.executescript("CREATE TABLE data(x); CREATE VIEW legacy AS SELECT x FROM data;")
        original = path.read_bytes()
        db = Database(path)
        before = db.schema()
        writer.execute("BEGIN EXCLUSIVE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            db.schema()
        assert writer.in_transaction
        writer.rollback()
        assert db.schema() == before
        assert db.rows("legacy")["rows"] == []
        assert path.read_bytes() == original


def test_partial_version_schema_keeps_legacy_history_without_invalid_join(tmp_path):
    path = tmp_path / "partial.db"
    with closing(sqlite3.connect(path)) as writer:
        writer.executescript("""
            CREATE TABLE generation_plans(plan_id, title, phase_id);
            INSERT INTO generation_plans VALUES ('p','Lobby','phase');
            CREATE TABLE generation_phase_files(phase_id);
            CREATE TABLE scenes(scene_id, name, file_name);
            INSERT INTO scenes VALUES ('s','Lobby','A.3dm');
            CREATE TABLE generation_plan_scenes(plan_id, scene_id);
            INSERT INTO generation_plan_scenes VALUES ('p','s');
            CREATE TABLE plan_versions(plan_id, version_no, status, grounding, goal);
            INSERT INTO plan_versions VALUES ('p',1,'old','past','previous');
        """)
        db = Database(path)
        options = db.domain_options(file="A.3dm", search="Lobby")
        assert [x["id"] for x in options["plan_outline"]["items"]] == ["p"]
        assert options["plan_outline"]["items"][0]["status"] is None
        assert any("미기록" in note for note in options["notes"])
        legacy = db.domain_page("tasks", file="A.3dm")["groups"][0]
        assert legacy["current_version"] is None and legacy["version_no"] == 1
        assert legacy["file_names"] == ["A.3dm"]
        writer.execute("ALTER TABLE generation_plans ADD COLUMN version_no INTEGER DEFAULT 2")
        now = db.domain_page("tasks", file="A.3dm")["groups"][0]
        assert now["version_no"] == 2 and now["current_version"] == 2
        assert not now.get("goal") and not now.get("status")
        assert db.domain_page("tasks", focus="p", version_no=1)["groups"][0]["goal"] == "previous"
        writer.execute("UPDATE generation_plans SET version_no=NULL")
        writer.commit()
        missing = db.domain_page("tasks", focus="p")
        assert missing["groups"][0]["version_no"] is None
        assert not missing["groups"][0].get("goal")
        assert any("미기록" in note for note in missing["notes"])


def test_plan_edges_do_not_grant_membership_or_merge_opposite_directions(tmp_path):
    path = tmp_path / "edges.db"
    with closing(sqlite3.connect(path)) as writer:
        writer.executescript("""
            CREATE TABLE generation_plans(plan_id, title, previous_id, child_plan_json, depends_on_json);
            INSERT INTO generation_plans VALUES
              ('P','Lobby','Q','["U"]','["Q","Q"]'),
              ('Q','Hall','P',NULL,'["P"]'), ('U','Unassigned',NULL,NULL,NULL);
            CREATE TABLE generation_plan_files(plan_id, file_name);
            INSERT INTO generation_plan_files VALUES ('P','A.3dm');
        """)
    db = Database(path)
    outline = db.domain_options(file="A.3dm")["plan_outline"]["items"]
    assert [(item["id"], item["child_count"]) for item in outline] == [("P", 0)]
    group = db.domain_page("tasks", focus="P")["groups"][0]
    assert [(link["type"], link["id"]) for link in group["relations"]] == [
        ("child", "U"), ("dependent", "Q"), ("depends_on", "Q"), ("next", "Q"), ("previous", "Q")
    ]


def test_reverse_index_respects_column_and_row_boundaries(tmp_path):
    path = tmp_path / "limits.db"
    with closing(sqlite3.connect(path)) as writer, writer:
        padding = ", ".join(f"c{i}" for i in range(MAX_COLUMNS - 2))
        writer.execute(f"CREATE TABLE generation_plans(plan_id, {padding}, previous_id, depends_on_json)")
        writer.executemany("INSERT INTO generation_plans(plan_id) VALUES (?)", [(f"p{i:04}",) for i in range(2001)])
        writer.execute("UPDATE generation_plans SET previous_id='p2000' WHERE plan_id IN ('p0000','p1999')")
        writer.execute("UPDATE generation_plans SET previous_id='p0000' WHERE plan_id='p2000'")
        writer.execute("UPDATE generation_plans SET depends_on_json=? WHERE plan_id='p0001'", ('["p2000"]',))
    db = Database(path)
    page = db.domain_page("tasks", focus="p2000")
    assert any("2000" in note for note in page["notes"])
    assert [(item["type"], item["id"]) for item in page["groups"][0]["relations"]] == [
        ("next", "p0000"), ("next", "p1999"), ("previous", "p0000"),
    ]
    assert [item["type"] for item in db.domain_page("tasks", focus="p0000")["groups"][0]["relations"]] == ["previous"]
    with closing(sqlite3.connect(path)) as writer, writer:
        writer.execute("UPDATE generation_plans SET previous_id='p2000' WHERE plan_id<'p0201'")
    page = db.domain_page("tasks", focus="p2000")
    assert len(page["groups"][0]["relations"]) == 200
    assert page["groups"][0]["relations"][-1]["id"] == "p0199"
    assert any("인접 Plan" in note for note in page["notes"])
