from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection
import json
import sqlite3
from unittest.mock import patch

import pytest

from dashboard import server as dashboard_server
from dashboard_sample import serve_database


def _post(server, route, payload, *, headers=None):
    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
        conn.request("POST", route, body=json.dumps(payload), headers=headers or {})
        res = conn.getresponse()
        return res.status, json.loads(res.read())


def test_open_local_artifact_boundary_rules(tmp_path):
    project_root = tmp_path / "project"
    rhinobeyond_dir = project_root / ".rhinobeyond"
    produced_dir = rhinobeyond_dir / "produced" / "plan_abc" / "01"
    produced_dir.mkdir(parents=True)
    pdf = produced_dir / "sheet.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    script = project_root / "run.ps1"
    script.write_text("Write-Output 1\n", encoding="utf-8")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-1.4")

    db_path = rhinobeyond_dir / "scene.sqlite3"
    with closing(sqlite3.connect(db_path)) as writer, writer:
        writer.execute("CREATE TABLE notes(label TEXT)")

    assert dashboard_server.project_root_for_database(db_path) == project_root.resolve()

    opened = []
    with serve_database(db_path) as server, patch.object(dashboard_server, "_launch_local_path", side_effect=opened.append):
        auth = {"X-Dashboard-Token": server.token}

        assert _post(server, "/api/open-artifact", {"path": str(pdf)})[0] == HTTPStatus.FORBIDDEN

        status, body = _post(server, "/api/open-artifact", {"path": str(pdf)}, headers=auth)
        assert status == HTTPStatus.OK
        assert body["opened"] == str(pdf.resolve())

        rel = ".rhinobeyond/produced/plan_abc/01"
        for item in (rel, rel + "/sheet.pdf", 'file: "' + rel + '/draft.xyz"', str(outside)):
            status, body = _post(server, "/api/open-artifact", {"action": "copy", "path": item}, headers=auth)
            assert status == HTTPStatus.OK
            assert body["copy"] == str(project_root / item.removeprefix("file: ").strip('"'))
        assert opened == [pdf.resolve()]
        assert _post(server, "/api/open-artifact", {"database": "old", "path": rel}, headers=auth)[0] == 409
        status, body = _post(server, "/api/open-artifact", {"path": rel}, headers=auth)
        assert status == HTTPStatus.OK
        assert body["opened"] == str(produced_dir.resolve())

        typed_en = "file: .rhinobeyond/produced/plan_abc/01/sheet.pdf"
        status, body = _post(server, "/api/open-artifact", {"path": typed_en}, headers=auth)
        assert status == HTTPStatus.OK
        assert body["opened"] == str(pdf.resolve())

        typed_ko = "파일: .rhinobeyond/produced/plan_abc/01/sheet.pdf"
        status, body = _post(server, "/api/open-artifact", {"path": typed_ko}, headers=auth)
        assert status == HTTPStatus.OK
        assert body["opened"] == str(pdf.resolve())

        assert _post(server, "/api/open-artifact", {"path": str(outside)}, headers=auth)[0] == HTTPStatus.FORBIDDEN
        assert _post(server, "/api/open-artifact", {"path": "../outside.pdf"}, headers=auth)[0] == HTTPStatus.FORBIDDEN
        assert _post(server, "/api/open-artifact", {"path": str(script)}, headers=auth)[0] == HTTPStatus.FORBIDDEN
        assert _post(server, "/api/open-artifact", {"path": ".rhinobeyond/missing.pdf"}, headers=auth)[0] == HTTPStatus.NOT_FOUND

    assert opened == [pdf.resolve(), produced_dir.resolve(), pdf.resolve(), pdf.resolve()]
