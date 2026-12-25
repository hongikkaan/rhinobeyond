"""Loopback-only HTTP entry point for the local SQLite dashboard."""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .database import Database

WEB = Path(__file__).with_name("web")
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    # One cooperative stop signal per fixed port in the current Windows session.
    # There is no HTTP shutdown endpoint and no lookup or termination by PID.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.OpenEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = (wintypes.HANDLE,)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

BLOCKED_OPEN_SUFFIXES = frozenset({
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse",
    ".wsf", ".wsh", ".msi", ".msp", ".com", ".scr", ".pif", ".hta",
    ".reg", ".lnk", ".py", ".pyw", ".sh",
})


def project_root_for_database(db_path: Path) -> Path:
    resolved = db_path.expanduser().resolve()
    if resolved.parent.name.lower() == ".almond":
        return resolved.parent.parent.resolve()
    return resolved.parent.resolve()


def project_status(db_path: Path) -> dict:
    directory = db_path.parent.parent.parent / ".orchestrate"
    fallback = directory.parent / "orchestrate" / "status.json"
    try:
        path = directory / "state.json"
        if not path.exists():
            path = directory / "status.json"
        if not path.exists():
            path = fallback
        if path.resolve() != path:
            return {"message": f"연결된 외부 경로를 읽을 수 없습니다. {path}"}
        if not path.is_file():
            return {"message": f"{directory}의 state.json, status.json과 {fallback}을 찾을 수 없습니다."}
        with path.open("rb") as stream:
            data = stream.read(1_048_577)
        if len(data) > 1_048_576:
            return {"message": "상태 파일이 1 MB를 초과합니다."}
        status = json.loads(data.decode("utf-8-sig"))
        if not isinstance(status, (dict, list)):
            raise ValueError
        json.dumps(status, allow_nan=False)
        return {"status": status, "source": "orchestrate/status.json" if path == fallback else path.name}
    except (OSError, RuntimeError, ValueError):
        return {"message": "상태 파일을 읽지 못했습니다. JSON 형식을 확인하세요."}


def _launch_local_path(target: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(target))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


def artifact_path(raw_path: str, project_root: Path) -> Path:
    if not isinstance(raw_path, str):
        raise ValueError("열 파일 경로가 올바르지 않습니다.")
    cleaned = re.sub(r"^(?:file|파일)\s*:\s*", "", raw_path.strip(), flags=re.IGNORECASE).strip().strip('"').strip("'")
    if not cleaned or any(ch in cleaned for ch in ("\r", "\n", "\0")):
        raise ValueError("열 파일 경로가 비어 있거나 올바르지 않습니다.")
    candidate = Path(cleaned)
    if candidate.anchor and not candidate.is_absolute():
        raise ValueError("드라이브와 전체 경로를 지정해 주세요.")
    return Path(os.path.normpath(project_root / candidate))


def open_local_artifact(raw_path: str, project_root: Path, *, opener=None) -> Path:
    root = project_root.resolve()
    candidate = artifact_path(raw_path, root)
    if not candidate.is_relative_to(root):
        raise PermissionError("프로젝트 루트 바깥의 경로는 열 수 없습니다.")
    target = candidate.resolve()
    if not target.is_relative_to(root):
        raise PermissionError("프로젝트 루트 바깥의 경로는 열 수 없습니다.")
    if not target.exists():
        raise FileNotFoundError(f"경로가 존재하지 않습니다: {candidate}")
    if target.is_file() and target.suffix.lower() in BLOCKED_OPEN_SUFFIXES:
        raise PermissionError(f"실행 가능한 파일 형식({target.suffix})은 대시보드에서 열 수 없습니다.")
    (opener or _launch_local_path)(target)
    return target


def pick_database_file():
    """Use the desktop file picker; no file is uploaded or copied by the browser."""
    if sys.platform != "win32":
        raise ValueError("파일 선택 창은 Windows에서 사용할 수 있습니다.")
    script = r'''
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
Add-Type -AssemblyName System.Windows.Forms
$picker = New-Object System.Windows.Forms.OpenFileDialog
$picker.Title = 'Almond - Select SQLite DB'
$picker.Filter = 'SQLite (*.sqlite3;*.sqlite;*.db)|*.sqlite3;*.sqlite;*.db|All files (*.*)|*.*'
try {
    if ($picker.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
        ConvertTo-Json -Compress -InputObject $picker.FileName
    } else { 'null' }
} finally { $picker.Dispose() }
'''
    result = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", script],
                            capture_output=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError("파일 선택 창을 열지 못했습니다. 다시 시도해 주세요.")
    return json.loads(result.stdout.lstrip("\ufeff").strip())


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets two running dashboards receive the same URL.
    if sys.platform == "win32":
        allow_reuse_address = False

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, database=None, port=0):
        selected = Database(database) if database else None
        self.database = selected
        self.token = secrets.token_urlsafe(32)
        self.open_lock = threading.Lock()
        self.tab_channel = None
        self.launch_code = None
        self.launch_path = None
        self.stop_event = None
        # A bind failure calls server_close(), which needs the launch state.
        super().__init__(("127.0.0.1", port), DashboardHandler)

    def prepare_launch(self):
        # Only the local launcher receives this single-use code. Never put the API token on disk.
        self.tab_channel = secrets.token_urlsafe(16)
        self.launch_code = secrets.token_urlsafe(32)
        self.launch_deadline = time.monotonic() + 120
        with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as page:
            self.launch_path = Path(page.name)
            page.write(f'<!doctype html><meta charset="utf-8"><title>Almond Dashboard</title>'
                       f'<form method="post" action="{self.origin}/">'
                       f'<input type="hidden" name="launch" value="{self.launch_code}"></form>'
                       '<script>document.forms[0].submit()</script>')
        return self.launch_path

    def clear_launch(self):
        self.launch_code = None
        if self.launch_path:
            self.launch_path.unlink(missing_ok=True)
            self.launch_path = None

    def server_close(self):
        try:
            if self.stop_event:
                kernel.CloseHandle(self.stop_event)
                self.stop_event = None
            self.clear_launch()
        finally:
            super().server_close()

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"

    @property
    def url(self):
        return self.origin + "/#" + self.token


class DashboardHandler(BaseHTTPRequestHandler):
    def handle_one_request(self):
        # A client can disappear before the request line or headers reach do_GET/do_POST.
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def log_message(self, *_):
        pass  # Paths, query terms and access tokens stay out of HTTP logs.

    def _reply(self, status, payload, content_type="application/json; charset=utf-8"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=True, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        try:
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:
            self.close_connection = True

    def _allowed(self, api=False):
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self._reply(403, {"error": "로컬 대시보드 주소로 접속해 주세요."})
            return False
        origin = self.headers.get("Origin")
        if origin and origin != self.server.origin:
            self._reply(403, {"error": "다른 사이트에서의 요청은 허용되지 않습니다."})
            return False
        if api and not secrets.compare_digest(self.headers.get("X-Dashboard-Token", "").encode("utf-8"), self.server.token.encode("utf-8")):
            self._reply(403, {
                "error_code": "dashboard_auth",
                "error": ("서버에 연결됐지만 이 탭의 인증 정보가 없습니다. 같은 브라우저 프로필에서 실행기가 연 탭을 확인하세요. "
                          "모두 닫았다면 Almond DB Dashboard.cmd를 다시 실행해 DB를 선택하세요."
                          if self.server.tab_channel else "대시보드 인증이 만료되었습니다. 패널을 다시 열어 주세요."),
            })
            return False
        return True

    def _error(self, exc):
        if isinstance(exc, sqlite3.OperationalError) and ("locked" in str(exc) or "busy" in str(exc)):
            message = "다른 작업이 DB를 사용 중입니다. 잠시 후 다시 조회해 주세요. 잠금은 변경하지 않았습니다."
        elif isinstance(exc, sqlite3.OperationalError) and "interrupted" in str(exc):
            message = "조회가 2초 제한을 넘었습니다. 검색·정렬을 해제하거나 더 작은 테이블을 선택해 주세요."
        elif isinstance(exc, sqlite3.DatabaseError):
            message = "SQLite DB를 읽지 못했습니다. 파일 형식·접근 권한 또는 선택한 테이블/뷰를 확인해 주세요."
        elif isinstance(exc, OSError):
            message = "파일을 열 수 없습니다. 이 컴퓨터의 DB 파일 경로와 읽기 권한을 확인해 주세요."
        else:
            message = str(exc)
        self._reply(400, {"error": message})

    def _index(self, *, authenticated=False):
        page = (WEB / "index.html").read_bytes()
        meta = ""
        if self.server.tab_channel:
            # Public identifier scopes tab sharing to this standalone server run.
            meta += f'<meta name="dashboard-channel" content="{self.server.tab_channel}">'
        if authenticated:
            meta += f'<meta name="dashboard-token" content="{self.server.token}">'
        self._reply(200, page.replace(b"</head>", meta.encode() + b"</head>"), "text/html; charset=utf-8")

    def do_GET(self):
        request = urlsplit(self.path)
        api = request.path.startswith("/api/")
        if not self._allowed(api):
            return
        if request.path == "/":
            return self._index()
        assets = {"/app.js": ("app.js", "text/javascript; charset=utf-8"),
                  "/vendor/markdown-it.min.js": ("vendor/markdown-it.min.js", "text/javascript; charset=utf-8"),
                  "/markdown.js": ("markdown.js", "text/javascript; charset=utf-8"),
                  "/domain.js": ("domain.js", "text/javascript; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8")}
        if request.path == "/favicon.ico":
            self._reply(204, b"", "image/x-icon")
            return
        if request.path in assets:
            name, mime = assets[request.path]
            self._reply(200, (WEB / name).read_bytes(), mime)
            return
        params = parse_qs(request.query)
        get = lambda key, default="": params.get(key, [default])[0]
        try:
            database = self.server.database
            if request.path == "/api/schema":
                self._reply(200, database.schema() if database else {"tables": [], "name": None})
            elif request.path in ("/api/project-status", "/api/rows", "/api/filters", "/api/values", "/api/domain", "/api/domain-detail", "/api/domain-options"):
                if database is None:
                    raise ValueError("먼저 DB 파일을 선택해 주세요.")
                # Stale requests cannot accidentally display rows from a newly selected file.
                if get("database") != str(database.path):
                    self._reply(409, {"error": "선택한 DB가 바뀌었습니다. 구조 새로고침을 눌러 주세요."})
                    return
                if request.path == "/api/project-status":
                    result = project_status(database.path)
                elif request.path == "/api/domain":
                    result = database.domain_page(get("view"), search=get("search"), focus=get("focus"),
                                                  parent=get("parent"), file=get("file"), phase=get("phase"), scene=get("scene"),
                                                  status=get("status"), execution=get("execution"),
                                                  version_no=int(get("version_no")) if "version_no" in params else None,
                                                  offset=int(get("offset", "0")), limit=int(get("limit", "20")))
                elif request.path == "/api/domain-options":
                    result = database.domain_options(file=get("file"), phase=get("phase"), scene=get("scene"),
                                                     status=get("status"), execution=get("execution"), search=get("search"))
                elif request.path == "/api/domain-detail":
                    result = database.domain_detail(get("view"), get("id"), get("parent"),
                                                    int(get("version_no")) if "version_no" in params else None)
                elif request.path.endswith("/rows"):
                    filters = json.loads(get("filters", "{}"))
                    if not isinstance(filters, dict):
                        raise ValueError("열 필터가 올바르지 않습니다.")
                    result = database.rows(get("table"), offset=int(get("offset", "0")),
                                           limit=int(get("limit", "50")), search=get("search"),
                                           sort=get("sort"), descending=get("descending") == "true",
                                           filters=filters)
                elif request.path.endswith("/filters"):
                    result = database.filter_options(get("table"))
                elif request.path.endswith("/values"):
                    result = database.filter_options(get("table"), column=get("column"), offset=int(get("offset", "0")))
                self._reply(200, result)
            else:
                self._reply(404, {"error": "페이지가 없습니다."})
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)

    def do_POST(self):
        if self.path == "/":
            # File-origin navigation only. API requests still require the normal Origin and token.
            server = self.server
            code = server.launch_code
            if (code and self.headers.get("Host") == urlsplit(server.origin).netloc
                    and self.headers.get("Origin") == "null"
                    and self.headers.get_content_type() == "application/x-www-form-urlencoded"):
                expected = f"launch={code}".encode()
                body = self.rfile.read(len(expected)) if self.headers.get("Content-Length") == str(len(expected)) else b""
                with server.open_lock:
                    if (server.launch_code == code and time.monotonic() < server.launch_deadline
                            and secrets.compare_digest(body, expected)):
                        server.clear_launch()
                        self._index(authenticated=True)
                        return
            self._reply(403, {"error": "실행 링크가 만료되었습니다. 대시보드를 다시 실행해 주세요."})
            return
        if not self._allowed(True):
            return
        if self.path not in ("/api/open", "/api/pick", "/api/open-artifact"):
            self._reply(404, {"error": "페이지가 없습니다."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16_384:
                raise ValueError("DB 파일 경로가 너무 길거나 비어 있습니다.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("파일 선택 요청이 올바르지 않습니다.")
            if self.path == "/api/open-artifact":
                database = self.server.database
                if database is None:
                    raise ValueError("먼저 DB 파일을 선택해 주세요.")
                root = project_root_for_database(database.path)
                if body.get("database", str(database.path)) != str(database.path):
                    self._reply(409, {"error": "선택한 DB가 바뀌었습니다. 새로고침해 주세요."})
                    return
                if body.get("action") == "copy":
                    self._reply(200, {"copy": str(artifact_path(body.get("path"), root))})
                    return
                if body.get("action", "open") != "open":
                    raise ValueError("지원하지 않는 경로 동작입니다.")
                try:
                    opened = open_local_artifact(body.get("path", ""), root)
                except PermissionError as exc:
                    self._reply(403, {"error": str(exc)})
                    return
                except FileNotFoundError as exc:
                    self._reply(404, {"error": str(exc)})
                    return
                self._reply(200, {"opened": str(opened)})
                return
            with self.server.open_lock:
                path = pick_database_file() if self.path == "/api/pick" else body.get("path")
                if self.path == "/api/pick" and path is None:
                    self._reply(200, {"cancelled": True})
                    return
                if not isinstance(path, str) or not path.strip():
                    raise ValueError("DB 파일을 선택해 주세요.")
                candidate = Database(path.strip().strip('"'))
                schema = candidate.schema()
                self.server.database = candidate
            self._reply(200, schema)
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._error(exc)


def _request_replacement(name):
    event = kernel.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
    if not event:
        return False
    try:
        return bool(kernel.SetEvent(event))
    finally:
        kernel.CloseHandle(event)


def _start_server(database, port):
    if not port or sys.platform != "win32":
        return DashboardServer(database, port)
    name = rf"Local\RhinoBeyond.Dashboard.Standalone.{port}"
    try:
        server = DashboardServer(database, port)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        if not _request_replacement(name):
            raise OSError(f"{port} 포트가 사용 중입니다. 이전 버전 대시보드라면 해당 창에서 Ctrl+C로 종료한 뒤 다시 실행하세요.") from exc
        deadline = time.monotonic() + 5
        while True:
            time.sleep(0.1)
            try:
                server = DashboardServer(database, port)
                break
            except OSError as retry:
                if retry.errno != errno.EADDRINUSE or time.monotonic() >= deadline:
                    raise
    server.stop_event = kernel.CreateEventW(None, True, False, name)
    if not server.stop_event:
        error = ctypes.WinError(ctypes.get_last_error())
        server.server_close()
        raise error
    return server


def _serve(server):
    if not server.stop_event:
        return server.serve_forever()
    server.timeout = 0.2
    while kernel.WaitForSingleObject(server.stop_event, 0) == 258:  # WAIT_TIMEOUT
        server.handle_request()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Almond SQLite 읽기 전용 대시보드")
    parser.add_argument("database", nargs="?", help="SQLite DB 파일 경로")
    parser.add_argument("--port", type=int, default=18765, help="기본값: 18765 (0은 자동 선택)")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    try:
        server = _start_server(args.database, args.port)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"DB 대시보드 시작 실패: {exc}\n")
    try:
        # The embedded Rhino panel reads its private launch URL from a pipe.
        embedded = args.no_browser and args.port == 0
        address = server.url if embedded else server.origin + "/"
        print(f"Almond DB Dashboard: {address}", flush=True)
        print("읽기 전용 · 종료: 이 창에서 Ctrl+C", flush=True)
        if not embedded:
            launch = server.prepare_launch()
            if args.no_browser or not webbrowser.open(launch.as_uri()):
                print(f"2분 안에 이 파일을 브라우저로 여세요: {launch}", flush=True)
        _serve(server)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
