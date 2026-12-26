"""The beyond MCP host for local RhinoBeyond connections."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from uuid import uuid4

sys.dont_write_bytecode = True
import mcp_types as types
from jsonschema import Draft202012Validator
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.lowlevel.server import Server
from mcp.server.stdio import stdio_server
from rhinobeyond.context.policy import policy_result
from rhinobeyond.modeling_guidance import startup_instructions
from rhinobeyond.output_contracts import public_tool_contract
from rhinobeyond.asset.category_menu import TOOLS as CATEGORY_TOOLS, category_examples, category_input_schema
from rhinobeyond.model.face_edit import unconfirmed as unconfirmed_face_edit
from rhinobeyond.drawing.plan_section import unconfirmed_result as unconfirmed_plan_section
from rhinobeyond.tool_response import without_duplicate_text

from host_runtime import (DATA, PYTHON, ROOT, VERSION, WORKER_STATE_TOOL, check_contract, catalog_identity,
                          load_catalog, validate_worker_tools)
from library_paths import bound_library_dirs
from winpipe import PipeControl, read_hosts
from binding_watch import BindingWatcher
from capture_menu import apply_menu_schema, common_mode_ids
from execution_recovery import ExecutionRecoveryStore, read_bound_execution
from execution_invocation import GET_EXECUTION, ExecutionInvocations, Invocation, json_result, error_result, result_dict
from session_close import SessionCloser
from retained_records import session_environment

DESCRIPTION = 'beyond는 RhinoBeyond를 통해 Rhino의 건축 설계·모델링·도면 작업과 연결 관리를 제공합니다.'
RESPONSE_STRUCTURED_ONLY = "structured_only"
RESPONSE_INCLUDE_TEXT = "include_text"
UNSAVED_DOCUMENT = ("Save this Rhino document as a local .3dm, then refresh "
                    "connect_01-list_up tool before connecting.")
UNBOUND_TOOLS = {"context_01-get_policy", "connect_01-list_up", "connect_02-session", "connect_03-start_session"}
MANAGEMENT_TOOLS = {
    "connect_01-list_up": "list_connections",
    "connect_02-session": "connect",
    "connect_03-start_session": "start_session",
    "connect_04-disconnect": "disconnect",
    "connect_05-close_session": "close_session",
}
POLICY_TOOL = "context_01-get_policy"
CHANGE_HOLON_MEMBERSHIP = "scene_14-change_holon_membership"
ASSIGN_MATERIAL = "model_01-assign_material"
MISSING_CONNECTION = "connection_id가 지정되지 않았습니다"
UNKNOWN_CONNECTION = "이 connection_id의 활성 연결이 없습니다. 대상 문서에 다시 연결하세요."

ASSET_PLACE = "asset_02-place"
DIAGRAM_PLACE = "diagram_03-place"
ASSET_PUBLICATIONS = {"asset_03-refresh", "asset_04-register"}
ASSET_TOOLS = {"asset_00-search_list", "asset_01-get", ASSET_PLACE, *ASSET_PUBLICATIONS}


def asset_error(name, message, *, code, invocation=None):
    fields = {}
    diagram = name == DIAGRAM_PLACE
    if invocation is not None and invocation.worker_dispatched:
        receipt = invocation.worker_result
        evidence = (receipt.structured_content or {}) if receipt is not None else {}
        if receipt is not None:
            executed = not receipt.is_error and evidence.get("status") == "executed"
            invalid_arguments = receipt.is_error and evidence.get("error_code") == "invalid_arguments"
            if executed or invalid_arguments:
                # Connection cleanup can fail after the tool result is already known.
                return receipt
        if name in {ASSET_PLACE, DIAGRAM_PLACE}:
            # A worker receipt can prove a preflight rejection or a partial write
            # even when the connection itself still needs to be reconciled.
            if evidence.get("status") == "error" and (
                evidence.get("mutation_applied") is False or evidence.get("requires_reconciliation") is True
            ):
                return receipt
            code = "asset_placement_unconfirmed"
            keys = (("object_guid", "block_definition", "definition_created", "bounds") if diagram else
                    ("rhino_guid", "imported_guids", "definition_refreshed", "affected_existing_instances"))
            fields = {key: evidence[key] for key in keys if key in evidence}
            fields.update(mutation_applied=None, mutation_state="unknown", requires_reconciliation=True)
            guide = "Rhino 문서에서 해당 블록과 배치 위치를 확인하세요. 미적용이 확인될 때만 다시 호출하세요."
            if diagram:
                message = f"{message} {guide}"
            else:
                fields["next_step_guide"] = guide
        elif name in ASSET_PUBLICATIONS:
            if evidence.get("status") == "error" and "registration_applied" in evidence:
                return receipt
            code = "asset_publication_unconfirmed"
            fields = {"registration_applied": None, "requires_reconciliation": True,
                      "next_step_guide": "등록 3DM과 라이브러리 manifest의 현재 리비전을 확인하세요. "
                                         "미발행이 확인될 때만 다시 호출하세요."}
    elif name == ASSET_PLACE:
        fields = {"mutation_applied": False, "mutation_state": "not_started"}
    elif name in ASSET_PUBLICATIONS:
        fields = {"registration_applied": False}
    response = json_result({"status": "error", "error_code": code, "message": message, **fields}, name)
    response.is_error = True
    return response


def _membership_guide_connection(result: types.CallToolResult, connection_id: str) -> types.CallToolResult:
    body = result.structured_content or {}
    guide = body.get("next_step_guide")
    if guide is None:
        return result
    guide = {**guide, "arguments": {**guide["arguments"], "connection_id": connection_id}}
    return result.model_copy(update={"structured_content": {**body, "next_step_guide": guide}})


def exposed_tools(catalog: dict, *, mode_ids=()) -> list[types.Tool]:
    worker_tools = {tool["name"]: tool for tool in catalog["tools"]}
    if worker_tools.keys() & set(MANAGEMENT_TOOLS):
        raise RuntimeError("Management tool name collides with RhinoBeyond.")
    tools = []
    for name in (*worker_tools, *MANAGEMENT_TOOLS):
        contract = public_tool_contract(name)
        declaration = dict(worker_tools.get(name, {}), name=name,
                           description=contract["description"],
                           inputSchema=contract["input_schema"],
                           outputSchema=contract["output_schema"])
        tool = types.Tool.model_validate(declaration)
        apply_menu_schema(tool, mode_ids)
        tools.append(tool)
    return tools


class HostInUse(RuntimeError):
    pass


class HostOwnedByClient(HostInUse):
    def __init__(self, message: str, *, key: str, meta: dict | None = None):
        super().__init__(message)
        self.key = key
        self.meta = meta or {}


def _host_lock_key(record: dict) -> str:
    identity = f"{record['pid']}:{record['process_start_ticks']}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _lease_meta_path(data: Path, key: str) -> Path:
    return data / "clients" / f"{key}.meta.json"


def _takeover_path(data: Path, key: str) -> Path:
    return data / "clients" / f"{key}.takeover.json"


def _read_lease_meta(data: Path, key: str) -> dict:
    path = _lease_meta_path(data, key)
    if not path.is_file():
        return {}
    try:
        meta = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(meta, dict):
        return {}
    owner_busy = bool(meta.get("busy"))
    last_active = meta.get("last_active_at")
    idle_seconds = None
    if isinstance(last_active, (int, float)):
        idle_seconds = round(max(0.0, time.time() - float(last_active)), 1)
    result = {
        "owner_busy": owner_busy,
        "takeover_eligible": not owner_busy,
    }
    if isinstance(meta.get("model_path"), str) and meta["model_path"]:
        result["model_path"] = meta["model_path"]
    if isinstance(meta.get("owner_client"), str) and meta["owner_client"]:
        result["owner_client"] = meta["owner_client"]
    if isinstance(meta.get("owner_pid"), int):
        result["owner_pid"] = meta["owner_pid"]
    if idle_seconds is not None:
        result["owner_idle_seconds"] = idle_seconds
    return result


def host_lease(data: Path, record: dict):
    """Share the legacy barrier, exclusively own one Rhino control connection.

    An old singleton host still excludes every new active client. New adapters
    coexist while idle and new active clients share the barrier, but never the
    same Rhino pipe. Existing model/slot/role leases remain owned by the RHP.
    """
    from project import ExclusiveFile, FileLease
    leases = ExitStack()
    try:
        directory = data / "clients"
        directory.mkdir(parents=True, exist_ok=True)
        try:
            leases.enter_context(FileLease(data / "host.lock", shared=True))
        except OSError as exc:
            if exc.errno not in (32, 33):
                raise
            raise HostInUse("A legacy/previous RhinoBeyond stdio host is active. Finish its work and restart that MCP client to load the updated adapter.") from exc
        key = _host_lock_key(record)
        try:
            leases.enter_context(ExclusiveFile(directory / (key + ".lock")))
        except OSError as exc:
            if exc.errno not in (32, 33):
                raise
            raise HostOwnedByClient(
                "This Rhino is owned by another RhinoBeyond client. Keep that connection, "
                "or pass takeover=true to connect_02-session tool when idle, or start a separate Rhino with connect_03-start_session tool.",
                key=key,
                meta=_read_lease_meta(data, key),
            ) from exc
        return leases
    except BaseException:
        leases.close()
        raise


def start_rhino(model_path: str, data: Path):
    from session_start import RhinoStart
    return RhinoStart(model_path, data)


class Worker:
    """The same supervisor task enters and exits both AnyIO context managers."""

    def __init__(self, binding: dict, connection_id: str, catalog: dict):
        self.binding, self.connection_id, self.catalog = binding, connection_id, catalog
        self.session = None
        self.stop = asyncio.Event()
        self.ready = asyncio.get_running_loop().create_future()
        self.error = None
        self.owner = None

    async def start(self):
        self.owner = asyncio.create_task(self._own(), name="RhinoBeyond worker")
        await asyncio.shield(self.ready)

    async def _own(self):
        params = StdioServerParameters(
            command=str(PYTHON),
            args=["-B", "-u", str(ROOT / "external_worker.py"), "--session",
                  self.binding["ready_path"], "--port", str(self.binding["port"]),
                  "--connection-id", self.connection_id],
            env=dict(session_environment(os.environ), PYTHONDONTWRITEBYTECODE="1", RHINOBEYOND_WORKER_SESSION_TOKEN=self.binding["token"],
                     RHINOBEYOND_WORKER_CATALOG_ID=catalog_identity(self.catalog)),
            cwd=str(ROOT),
        )
        try:
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer, read_timeout_seconds=600.0) as session:
                    initialization = asyncio.create_task(self._initialize(session))
                    stopped = asyncio.create_task(self.stop.wait())
                    try:
                        done, _ = await asyncio.wait({initialization, stopped}, timeout=60,
                                                     return_when=asyncio.FIRST_COMPLETED)
                        if stopped in done:
                            raise RuntimeError("Worker closed during initialization.")
                        if initialization not in done:
                            raise TimeoutError("Worker initialization timed out.")
                        await initialization
                    finally:
                        initialization.cancel()
                        stopped.cancel()
                        await asyncio.gather(initialization, stopped, return_exceptions=True)
                    self.session = session
                    self.ready.set_result(None)
                    await self.stop.wait()
        except BaseException as exc:
            self.error = exc
            if not self.ready.done():
                self.ready.set_exception(exc)
        finally:
            self.session = None

    async def _initialize(self, session):
        await session.initialize()
        found, cursor = [], None
        while True:
            listing = await session.list_tools(
                params=types.PaginatedRequestParams(cursor=cursor) if cursor else None)
            found.extend(t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in listing.tools)
            cursor = listing.next_cursor
            if not cursor:
                break
            if len(found) > 256:
                raise RuntimeError("Unexpected worker catalog size.")
        validate_worker_tools(self.catalog, found)
        if WORKER_STATE_TOOL not in {t["name"] for t in found}:
            raise RuntimeError("Worker completion tracking is missing.")

    async def call(self, name: str, arguments: dict, *, caller_request_id=None):
        if self.session is None:
            raise RuntimeError("RhinoBeyond worker is disconnected.")
        meta = {"rhinobeyond/caller_request_id": caller_request_id} if caller_request_id else None
        return await self.session.call_tool(name, arguments, meta=meta)

    async def state(self):
        return result_dict(await asyncio.wait_for(self.call(WORKER_STATE_TOOL, {}), 10))

    async def close(self):
        self.stop.set()
        if self.owner is not None:
            await asyncio.shield(self.owner)

    def request_stop(self):
        self.stop.set()


@dataclass
class Connection:
    connection_id: str
    host_id: str
    control: object
    token: str
    binding: dict = field(default_factory=dict)
    worker: object = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    state: str = "connecting"
    reason: str = ""
    in_flight: bool = False
    closing: bool = False
    cleanup: dict | None = None
    watch_pending: bool = False
    watch_again: bool = False
    lease: object = None
    recovery_request_id: str = ""
    recovery_execution_id: str = ""
    retained_call: asyncio.Task | None = None
    lease_key: str = ""
    lease_record: dict = field(default_factory=dict)
    takeover_task: asyncio.Task | None = None
    connected_at: float = 0.0

    def session(self):
        reply = {"connection_id": self.connection_id, "state": self.state}
        if self.reason:
            reply["reason"] = self.reason
        return reply

    def target(self):
        reply = dict(self.session(), host_id=self.host_id)
        if self.binding.get("model_path"):
            reply["model_path"] = self.binding["model_path"]
        return reply


@dataclass
class StartAttempt:
    model_path: str
    launch: object = None
    task: asyncio.Task | None = None
    state: str = "starting"
    connection_id: str | None = None
    reason: str = ""


class Broker:
    def __init__(self, catalog: dict, data: Path = DATA, *,
                 control_factory=PipeControl, worker_factory=Worker, host_reader=read_hosts,
                 contract_check=check_contract, call_timeout: float = 420,
                 watcher_factory=BindingWatcher, lease_factory=host_lease,
                 starter_factory=start_rhino, queue_timeout: float = 10.0,
                 recovery_store_factory=ExecutionRecoveryStore, read_execution=read_bound_execution):
        self.catalog, self.data = catalog, data
        self.control_factory, self.worker_factory = control_factory, worker_factory
        self.host_reader, self.contract_check = host_reader, contract_check
        self.call_timeout = call_timeout
        self.queue_timeout = queue_timeout
        self.tools = exposed_tools(catalog)
        self.worker_tool_names = frozenset(tool["name"] for tool in catalog["tools"])
        self.connections: dict[str, Connection] = {}
        self.host_connections: dict[str, str] = {}
        self.background: set[asyncio.Task] = set()
        self.closing = False
        self.watcher_factory = watcher_factory
        self.watcher = None
        self.lease_factory, self.starter_factory = lease_factory, starter_factory
        self.starts: dict[str, StartAttempt] = {}
        self.recovery_store = recovery_store_factory(data)
        self.session_closer = SessionCloser(data)
        self._execution_reader = read_execution
        self.invocations = ExecutionInvocations(
            call_timeout=call_timeout, queue_timeout=queue_timeout,
            reject_pending_close=self.session_closer.reject_pending, check_binding=self._binding_status,
            read_execution=read_execution)

    def binding_changed(self, connection_id: str, error: str | None):
        conn = self.connections.get(connection_id)
        if conn is None or conn.closing or self.closing:
            return
        if error is not None:
            self.binding_invalidated(connection_id, error)
            return
        conn.watch_again = True
        if not conn.watch_pending:
            conn.watch_pending = True
            self.spawn(self._check_binding(conn))

    async def _binding_status(self, conn: Connection):
        # RHP verifies the same session token before reporting in-memory state.
        # Reading ready.json here could block RHP's atomic file replacement.
        status = await conn.control.request("status", session_token=conn.token)
        reason = status.get("reason")
        if reason or status.get("state") not in ("connected", "unconfirmed_or_running"):
            raise RuntimeError(str(reason or "Rhino disconnected this external binding."))

    async def _check_binding(self, conn: Connection):
        try:
            while conn.watch_again and not conn.closing and not self.closing:
                # Do not send UI status while a native call owns this lock:
                # a long-running Rhino script could otherwise time it out.
                async with conn.lock:
                    if conn.closing or self.closing:
                        return
                    conn.watch_again = False
                    try:
                        await self._binding_status(conn)
                    except Exception as exc:
                        conn.reason = str(exc)
                        # Existing detach still validates the owner and refuses
                        # to release Rhino locks when busy remains unconfirmed.
                        await self._dispose_locked(conn)
                        return
        finally:
            conn.watch_pending = False

    def binding_invalidated(self, connection_id: str, reason: str):
        conn = self.connections.get(connection_id)
        if conn is None or conn.closing or self.closing:
            return
        # Set this before waiting for the connection lock. Already queued calls
        # must not dispatch after the user requested disconnect in Rhino.
        conn.closing = True
        conn.state = "disconnecting"
        conn.reason = reason
        self.spawn(self._dispose(conn))

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.background.add(task)
        def finished(t):
            self.background.discard(t)
            if not t.cancelled():
                t.exception()  # Retrieve errors even if the outer client abandoned its request.
        task.add_done_callback(finished)
        return task

    async def list_connections(self):
        targets = []
        seen = set()
        for record in self.host_reader(self.data):
            host_id = record["host_id"]
            seen.add(host_id)
            existing = self.host_connections.get(host_id)
            if existing:
                targets.append(self.connections[existing].target())
                continue
            control = None
            lease = None
            try:
                self.session_closer.reject_pending(record)
                lease = self.lease_factory(self.data, record)
                control = self.control_factory(record)
                target = await control.request("describe")
                model_path = target.get("model_path")
                if not isinstance(model_path, str) or not model_path.strip():
                    target = {"state": "unavailable", "reason": UNSAVED_DOCUMENT}
                targets.append(dict(host_id=host_id, **{
                    key: target[key] for key in ("model_path", "state", "reason") if target.get(key)
                }))
            except HostOwnedByClient as exc:
                entry = {"host_id": host_id, "state": "in_use", "reason": str(exc)}
                for field_name in ("model_path", "owner_client", "owner_pid", "owner_busy",
                                   "owner_idle_seconds", "takeover_eligible"):
                    if field_name in exc.meta:
                        entry[field_name] = exc.meta[field_name]
                targets.append(entry)
            except HostInUse as exc:
                targets.append({"host_id": host_id, "state": "in_use", "reason": str(exc)})
            except Exception as exc:
                targets.append({"host_id": host_id, "state": "unavailable", "reason": str(exc)})
            finally:
                try:
                    if control is not None:
                        await control.close()
                finally:
                    if lease is not None:
                        lease.close()
        # Binding validity is tracked independently of the discovery advertisement.
        targets.extend(conn.target() for conn in self.connections.values() if conn.host_id not in seen)
        return {"targets": targets}

    async def start_session(self, model_path: str, request_id: str):
        if self.closing:
            raise RuntimeError("RhinoBeyond external host is closing.")
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
            raise ValueError("A nonempty request_id of at most 128 characters is required.")
        attempt = self.starts.get(request_id)
        if attempt is not None:
            if os.path.normcase(attempt.model_path) != os.path.normcase(model_path):
                raise RuntimeError("This request_id already names a different model. No new Rhino was started.")
            if attempt.state == "ready":
                conn = self.connections.get(attempt.connection_id)
                if conn is None:
                    raise RuntimeError("This start's connection has ended. No new Rhino was started; list existing Rhino documents before deliberately creating another session.")
                if conn.closing or conn.state not in {"ready", "recovering", "unconfirmed"}:
                    raise RuntimeError(f"Connection is {conn.state}: {conn.reason}.")
                return conn.session()
        else:
            self.contract_check(self.catalog)
            attempt = self.starts[request_id] = StartAttempt(model_path)
        if attempt.task is None or attempt.state == "waiting":
            attempt.state = "starting"
            attempt.task = self.spawn(self._start_session(attempt, request_id))
        return await asyncio.shield(attempt.task)

    async def _start_session(self, attempt: StartAttempt, request_id: str):
        try:
            if attempt.launch is None:
                attempt.launch = self.starter_factory(attempt.model_path, self.data)
            try:
                record = await attempt.launch.discover()
            except TimeoutError as exc:
                attempt.state = "waiting"
                attempt.reason = (f"Rhino startup not confirmed for request_id={request_id}, "
                                  f"PID={attempt.launch.identity['pid']}. Reuse the same request_id to check this process; do not launch a replacement automatically. {exc}")
                raise TimeoutError(attempt.reason) from exc
            if self.closing:
                raise RuntimeError("MCP client closed during startup. Rhino remains open; list its advertisement from the next client.")
            attempt.state = "connecting"
            result = await self.connect(record["host_id"], attempt.launch.model_path)
            attempt.connection_id, attempt.state, attempt.reason = result["connection_id"], "ready", ""
            return result
        except BaseException as exc:
            if attempt.state != "waiting":
                attempt.state, attempt.reason = "failed", str(exc)
            raise

    def _write_conn_meta(self, conn: Connection, *, busy: bool) -> None:
        if not conn.lease_key:
            return
        from project import write_json
        now = time.time()
        if not conn.connected_at:
            conn.connected_at = now
        client_label = os.environ.get("RHINOBEYOND_CLIENT_NAME") or Path(sys.argv[0]).stem or "beyond"
        payload = {
            "host_id": conn.host_id,
            "model_path": conn.binding.get("model_path", ""),
            "owner_pid": os.getpid(),
            "owner_client": client_label,
            "busy": busy,
            "connected_at": conn.connected_at,
            "last_active_at": now,
        }
        with suppress(OSError):
            write_json(_lease_meta_path(self.data, conn.lease_key), payload)

    def _clear_conn_meta(self, conn: Connection) -> None:
        if not conn.lease_key:
            return
        with suppress(OSError):
            _lease_meta_path(self.data, conn.lease_key).unlink(missing_ok=True)
        with suppress(OSError):
            _takeover_path(self.data, conn.lease_key).unlink(missing_ok=True)

    async def _watch_takeover(self, conn: Connection, key: str):
        marker = _takeover_path(self.data, key)
        while not conn.closing and not self.closing and conn.connection_id in self.connections:
            await asyncio.sleep(0.15)
            if conn.closing or self.closing:
                return
            if marker.is_file():
                busy = conn.in_flight or conn.lock.locked() or conn.state != "ready"
                self._write_conn_meta(conn, busy=busy)
                if not busy:
                    with suppress(OSError):
                        marker.unlink(missing_ok=True)
                    conn.reason = "Released on idle takeover request."
                    await self._dispose(conn)
                    return

    async def _acquire_lease(self, record: dict, *, takeover: bool):
        key = _host_lock_key(record)
        marker = _takeover_path(self.data, key)
        try:
            return self.lease_factory(self.data, record)
        except HostOwnedByClient as first_exc:
            if not takeover:
                raise
            meta = _read_lease_meta(self.data, key)
            if meta.get("owner_busy") is True:
                raise RuntimeError(
                    "This Rhino connection is currently busy running a tool; wait for it to become idle before takeover."
                ) from first_exc
            from project import write_json
            with suppress(OSError):
                write_json(marker, {"requested_at": time.time(), "requester_pid": os.getpid()})
            deadline = time.monotonic() + 5.0
            try:
                while time.monotonic() < deadline:
                    await asyncio.sleep(0.1)
                    try:
                        return self.lease_factory(self.data, record)
                    except HostOwnedByClient:
                        latest = _read_lease_meta(self.data, key)
                        if latest.get("owner_busy") is True:
                            raise RuntimeError(
                                "This Rhino connection became busy before takeover; retry when idle."
                            ) from first_exc
                raise first_exc
            finally:
                with suppress(OSError):
                    marker.unlink(missing_ok=True)

    async def connect(self, host_id: str, model_path: str, takeover: bool = False):
        if self.closing:
            raise RuntimeError("RhinoBeyond external host is closing.")
        self.contract_check(self.catalog)
        if host_id in self.host_connections:
            conn = self.connections[self.host_connections[host_id]]
            if os.path.normcase(conn.binding.get("model_path", "")) != os.path.normcase(model_path):
                raise RuntimeError("This connection belongs to a different model. Refresh connect_01-list_up tool.")
            if conn.state == "unconfirmed" and not conn.closing and not conn.lock.locked():
                async with conn.lock:
                    if conn.state == "unconfirmed" and not conn.closing:
                        await self.invocations.try_reconcile_unconfirmed(conn)
            # Selection permits recovery reads; invoke still gates ordinary
            # calls on ready and never clears an uncertain native operation.
            if conn.closing or conn.state not in {"ready", "recovering", "unconfirmed"}:
                raise RuntimeError(f"Connection is {conn.state}: {conn.reason}.")
            return conn.session()
        record = next((r for r in self.host_reader(self.data) if r["host_id"] == host_id), None)
        if record is None:
            raise RuntimeError("Rhino advertisement is stale. Refresh connect_01-list_up tool or reopen the saved document in Rhino.")
        self.session_closer.reject_pending(record)
        connection_id = uuid4().hex
        lease_key = _host_lock_key(record)
        lease = await self._acquire_lease(record, takeover=takeover)
        try:
            conn = Connection(connection_id, host_id, self.control_factory(record), uuid4().hex,
                              lease=lease, lease_key=lease_key, lease_record=dict(record))
        except BaseException:
            lease.close()
            raise
        self.connections[connection_id] = conn
        self.host_connections[host_id] = connection_id
        def ensure_open():
            if self.closing or conn.closing:
                raise RuntimeError("RhinoBeyond external host closed while this connection was starting.")

        async with conn.lock:
            try:
                description = await conn.control.request("describe")
                ensure_open()
                for _ in range(6):
                    if description.get("state") != "cleanup_pending":
                        break
                    await asyncio.sleep(0.5)
                    ensure_open()
                    description = await conn.control.request("describe")
                    ensure_open()
                current_model = description.get("model_path")
                if not isinstance(current_model, str) or not current_model.strip():
                    raise RuntimeError(UNSAVED_DOCUMENT)
                if os.path.normcase(current_model) != os.path.normcase(model_path):
                    raise RuntimeError("Rhino's saved model changed. Refresh the connection list.")
                if description.get("state") in {"unconfirmed_or_running", "cleanup_pending"}:
                    raise RuntimeError(
                        f"Rhino is currently {description.get('state')}: {description.get('reason') or 'waiting for previous session cleanup.'}"
                    )
                # Reject unresolved project storage before native attachment creates a generation.
                from project import project_paths
                project_paths(current_model, create=False)
                conn.binding = await conn.control.request(
                    "attach", model_path=model_path, document_serial=description["document_serial"],
                    pid=record["pid"], process_start_ticks=record["process_start_ticks"], session_token=conn.token)
                ensure_open()
                if (conn.binding.get("storage_protocol") != 2 or
                        not conn.binding.get("session_dir") or not conn.binding.get("ready_path")
                        or not conn.binding.get("call_root")):
                    raise RuntimeError("This Rhino plugin does not support shared storage sessions. Load the updated RhinoBeyond build.")
                if self.watcher is None:
                    self.watcher = self.watcher_factory(self.binding_changed)
                await self.watcher.add(connection_id, conn.binding)
                ensure_open()
                await self._binding_status(conn)
                ensure_open()
                await asyncio.to_thread(self.recovery_store.remember, conn.binding, connection_id=connection_id)
                ensure_open()
                conn.worker = self.worker_factory(conn.binding, connection_id, self.catalog)
                await conn.worker.start()
                ensure_open()
                state = await conn.worker.state()
                ensure_open()
                if state.get("pending") or state.get("uncertain"):
                    raise RuntimeError("Worker did not start in a clean state.")
                await conn.control.request("worker", session_token=conn.token, pid=state["pid"],
                                           process_start_ticks=state["process_start_ticks"])
                ensure_open()
                conn.state = "ready"
                with suppress(OSError):
                    _takeover_path(self.data, conn.lease_key).unlink(missing_ok=True)
                self._write_conn_meta(conn, busy=False)
                conn.takeover_task = self.spawn(self._watch_takeover(conn, conn.lease_key))
                return conn.session()
            except BaseException:
                await self._dispose_locked(conn)
                raise

    async def invoke(self, conn: Connection, name: str, arguments: dict, invocation: Invocation):
        # The shared runtime remains the admission gate implementation.
        self._write_conn_meta(conn, busy=True)
        try:
            return await self.invocations.invoke(conn, name, arguments, invocation)
        finally:
            self._write_conn_meta(conn, busy=conn.in_flight)

    async def _dispose(self, conn: Connection):
        conn.closing = True
        async with conn.lock:
            return await self._dispose_locked(conn)

    async def _dispose_closed_rhino(self, conn: Connection):
        """Called only after the close guard and exact process-exit evidence.

        Keep the host lease until worker EOF is complete. A dead process has
        released its OS/native leases; sending detach to a new PID is forbidden.
        """
        if conn.cleanup is not None and conn.cleanup.get("rhino_closed"):
            return
        conn.closing, conn.state = True, "closing"
        if self.watcher is not None:
            self.watcher.remove(conn.connection_id)
        if conn.takeover_task is not None and not conn.takeover_task.done():
            conn.takeover_task.cancel()
        if conn.worker is not None:
            await conn.worker.close()
        await conn.control.close()
        self._clear_conn_meta(conn)
        if conn.lease is not None:
            conn.lease.close()
            conn.lease = None
        self.connections.pop(conn.connection_id, None)
        if self.host_connections.get(conn.host_id) == conn.connection_id:
            self.host_connections.pop(conn.host_id, None)
        conn.cleanup = dict(connection_id=conn.connection_id, worker_closed=True,
                            rhino_closed=True, released=True, reason="",
                            pid=conn.binding.get("pid"), model_path=conn.binding.get("model_path"))

    async def _dispose_locked(self, conn: Connection):
        if conn.cleanup is not None:
            return conn.cleanup
        conn.closing = True
        conn.state = "closing"
        if conn.takeover_task is not None and not conn.takeover_task.done():
            conn.takeover_task.cancel()
        if self.watcher is not None:
            self.watcher.remove(conn.connection_id)
        worker_closed = conn.worker is None
        released = False
        errors = []
        try:
            if conn.worker is not None:
                try:
                    await conn.worker.close()
                    worker_closed = True
                except Exception as exc:
                    errors.append("Worker shutdown: " + str(exc))
            try:
                response = await conn.control.request("detach", session_token=conn.token)
                released = response.get("detached") is True
            except Exception as exc:
                errors.append(str(exc))
        finally:
            try:
                await conn.control.close()
            except Exception as exc:
                errors.append("Control shutdown: " + str(exc))
            finally:
                self.connections.pop(conn.connection_id, None)
                if self.host_connections.get(conn.host_id) == conn.connection_id:
                    self.host_connections.pop(conn.host_id, None)
                self._clear_conn_meta(conn)
                if conn.lease is not None:
                    conn.lease.close()
                    conn.lease = None
        conn.cleanup = {"connection_id": conn.connection_id, "worker_closed": worker_closed,
                        "rhino_closed": False, "released": released, "reason": "; ".join(errors),
                        "pid": conn.binding.get("pid"), "model_path": conn.binding.get("model_path")}
        return conn.cleanup

    async def disconnect(self, connection_id: str | None):
        conn = self.connections.get(connection_id)
        if conn is None:
            raise RuntimeError(UNKNOWN_CONNECTION)
        self.session_closer.reject_pending(conn.binding)
        if conn.lock.locked() or (conn.in_flight and conn.state == "ready"):
            raise RuntimeError("A call is still running. Wait for its result before disconnecting.")
        result = await self._dispose(conn)
        if not result["released"]:
            raise RuntimeError("RhinoBeyond worker closed; Rhino is retaining ownership until native work drains. "
                               "Check the document and RhinoBeyond connection status before reconnecting. " + result["reason"])
        reply = {"released": True}
        if result["reason"]:
            reply["reason"] = result["reason"]
        return reply

    async def call(self, name: str, arguments: dict, *, notify=None) -> types.CallToolResult:
        conn = None
        invocation = None
        try:
            connection_id = None
            if name not in UNBOUND_TOOLS:
                arguments = dict(arguments)
                connection_id = arguments.pop("connection_id", None)
                if connection_id is None or connection_id == "":
                    raise ValueError(MISSING_CONNECTION)
                if not isinstance(connection_id, str) or not re.fullmatch(r"[0-9a-f]{32}", connection_id):
                    raise ValueError("connection_id 형식이 올바르지 않습니다")
            elif "connection_id" in arguments:
                raise ValueError(f"{name} does not accept a connection_id.")
            operation = MANAGEMENT_TOOLS.get(name)
            if operation == "list_connections":
                return json_result(await self.list_connections(), name)
            if operation == "connect":
                return json_result(await asyncio.shield(self.spawn(self.connect(**arguments))), name)
            if operation == "start_session":
                return json_result(await self.start_session(**arguments), name)
            if operation == "close_session":
                close = self.session_closer.run(self, connection_id, **arguments)
                return json_result(await asyncio.shield(self.spawn(close)), name)
            if operation == "disconnect":
                if arguments:
                    raise ValueError("connect_04-disconnect tool takes no arguments.")
                return json_result(await asyncio.shield(self.spawn(self.disconnect(connection_id))), name)
            if name not in self.worker_tool_names:
                raise RuntimeError("Unknown RhinoBeyond tool.")
            if name == "script_03-get_execution" and arguments.get("request_id"):
                binding = await asyncio.to_thread(self.recovery_store.find_binding, arguments["request_id"],
                                                  connection_id=connection_id)
                conn = next((c for c in self.connections.values() if c.binding == binding), None)
                if conn is None:
                    value = await asyncio.to_thread(self._execution_reader, binding, arguments)
                    value.update(connection_state="unbound", requires_reconnect=True, recovery_only=True)
                    return json_result(value, name)
            else:
                conn = self.connections.get(connection_id)
            if conn is None:
                raise RuntimeError(UNKNOWN_CONNECTION)
            invocation = Invocation()
            monitor = asyncio.create_task(_report_wait(conn, invocation, notify)) if notify else None
            try:
                result = await asyncio.shield(self.spawn(self.invoke(conn, name, dict(arguments), invocation)))
            finally:
                if monitor:
                    monitor.cancel()
                    await asyncio.gather(monitor, return_exceptions=True)
            if name == CHANGE_HOLON_MEMBERSHIP:
                return _membership_guide_connection(result, connection_id)
            return result
        except asyncio.CancelledError:
            if invocation is not None:
                invocation.abandoned = True
            if (conn is not None and invocation is not None and invocation.worker_dispatched
                    and not conn.closing and conn.state == "ready"):
                # The shielded operation may finish. Its completion may clear busy,
                # but a lost caller result does not authorize an automatic retry.
                conn.state, conn.reason = "unconfirmed", "Caller stopped waiting; inspect the operation's outcome."
            raise
        except Exception as exc:
            if name in ASSET_TOOLS:
                code = "invalid_arguments" if connection_id is None else "asset_connection_unavailable"
                return asset_error(name, str(exc), code=code, invocation=invocation)
            if name == DIAGRAM_PLACE and invocation is not None and invocation.worker_dispatched:
                return asset_error(name, str(exc), code="asset_placement_unconfirmed", invocation=invocation)
            if name == "model_03-edit_planar_faces" and invocation is not None and invocation.worker_dispatched:
                response = json_result(unconfirmed_face_edit(arguments.get("edits"), str(exc)), name)
                response.is_error = True
                return response
            if name == "drawing_06-generate_plan_section" and invocation is not None and invocation.worker_dispatched:
                response = json_result(unconfirmed_plan_section(arguments.get("clipping_ids"), str(exc)), name)
                response.is_error = True
                return response
            if name == CHANGE_HOLON_MEMBERSHIP and invocation is not None and invocation.worker_dispatched:
                value = {"status": "error", "error_code": "component_reconciliation_required", "message": str(exc),
                         "mutation_applied": None, "requires_reconciliation": True, "requires_reconnect": True}
                holon_id = arguments.get("holon_id")
                if isinstance(holon_id, str) and holon_id.strip():
                    value.update(holon_id=holon_id, next_step_guide={
                        "tool": "scene_11-sync_holon",
                        "arguments": {"holon_id": holon_id},
                        "reason": "대상 문서에 다시 연결한 뒤 새 connection_id를 넣어 Holon의 저장 상태를 확인하세요.",
                    })
                response = json_result(value, name)
                response.is_error = True
                return response
            return error_result(str(exc))

    async def close(self):
        self.closing = True
        # Discovery may take minutes. Cancel only its wait; never kill the
        # launched Rhino, and let in-progress attach use normal cleanup.
        for attempt in self.starts.values():
            if attempt.state == "starting" and attempt.task is not None:
                attempt.task.cancel()
        current = list(self.connections.values())
        for conn in current:
            conn.closing = True
            if conn.worker is not None:
                conn.worker.request_stop()
        if self.watcher is not None:
            await self.watcher.close()
        await asyncio.gather(*(self._dispose(c) for c in current), return_exceptions=True)
        if self.background:
            await asyncio.gather(*list(self.background), return_exceptions=True)


WAIT_INTERVAL = 10.0


async def _report_wait(conn, invocation, notify):
    """Read worker bookkeeping only. Never dispatch another Rhino operation."""
    started = time.perf_counter()
    last = None
    while True:
        await asyncio.sleep(WAIT_INTERVAL)
        if not invocation.worker_dispatched:
            phase = "연결 대기 또는 실행 준비 중"
        elif invocation.worker_result is not None:
            phase = "결과 수신 후 연결 상태 확인 중"
        else:
            try:
                state = await asyncio.wait_for(conn.worker.state(), 2)
            except Exception:
                phase = "작업자 상태 응답 없음 · 실행 결과 미확인"
            else:
                phase = "작업자 응답 확인 · 도구 결과 대기"
                if state.get("operation_active"):
                    if state.get("native_pending"):
                        native = state.get("native") or {}
                        phase = {"queued": "Rhino 실행 대기열", "running": "Rhino 명령 처리 중",
                                 "sending": "Rhino 결과 전송 중"}.get(native.get("phase"), "Rhino 응답 대기")
                    elif state.get("external_requests"):
                        phase = "RhinoCode 실행 결과 대기"
        now = time.perf_counter()
        if phase != last:
            changed, last = now, phase
        elapsed = now - started
        message = f"{elapsed:.0f}초 경과 · {phase}"
        if now - changed >= 2 * WAIT_INTERVAL:
            message += f" · 관측한 단계가 {now - changed:.0f}초간 동일함 (정지 여부 미확인)"
        try:
            await asyncio.wait_for(notify(elapsed, message), 2)
        except Exception:
            return  # Progress delivery is optional and cannot fail a model operation.


class SessionAdapter:
    """MCP registration owns a catalog only, until an explicit management call."""

    def __init__(self, catalog, data=DATA, *, broker_factory=Broker):
        self.catalog, self.data, self.broker_factory = catalog, data, broker_factory
        self.tools = exposed_tools(catalog, mode_ids=common_mode_ids(read_hosts(data)))
        self.input_validators = {
            tool.name: Draft202012Validator(tool.input_schema) for tool in self.tools
            if tool.name in (POLICY_TOOL, GET_EXECUTION, ASSIGN_MATERIAL) or tool.name in MANAGEMENT_TOOLS
        }
        self.broker = None

    def _augment_basic_policy(self, entry: dict) -> dict:
        if not isinstance(entry, dict) or "tools" not in entry or "tools_summary" not in entry:
            return entry
        management_summaries = {
            tool.name: next(
                (line.strip() for line in (tool.description or "").splitlines() if line.strip()),
                "",
            )
            for tool in self.tools
            if tool.name in MANAGEMENT_TOOLS
        }
        tools = sorted({*entry["tools"], *management_summaries})
        tools_summary = {**entry["tools_summary"], **management_summaries}
        return {
            **entry,
            "tools": tools,
            "tools_summary": {name: tools_summary[name] for name in tools},
        }

    def list_tools(self):
        projects = set()
        if self.broker is not None:
            # Attach registers connections before their model paths are known.
            projects = {
                Path(model_path).parent for conn in self.broker.connections.values()
                if isinstance(model_path := conn.binding.get("model_path"), str) and model_path.strip()
            }
        project = next(iter(projects)) if len(projects) == 1 else None
        categories = category_examples(bound_library_dirs(), relative_base=project)
        return [
            tool.model_copy(update={"input_schema": category_input_schema(tool.name, tool.input_schema, categories)})
            if tool.name in CATEGORY_TOOLS else tool
            for tool in self.tools
        ]

    async def call(self, name, arguments, *, notify=None):
        if name not in UNBOUND_TOOLS and not arguments.get("connection_id"):
            if name in ASSET_TOOLS:
                return asset_error(name, MISSING_CONNECTION, code="invalid_arguments")
            return error_result(MISSING_CONNECTION, code="invalid_arguments")
        validator = self.input_validators.get(name)
        if validator is not None:
            failure = next(validator.iter_errors(arguments), None)
            if failure is not None:
                message = f"{failure.json_path}: {failure.message}"
                return error_result(message, code="invalid_arguments")
        if name == POLICY_TOOL:
            try:
                result = policy_result(**arguments)
                structured = result.structured_content
                if not result.is_error and isinstance(structured, dict):
                    if structured.get("selected_policy") == "basic":
                        structured = self._augment_basic_policy(structured)
                    elif isinstance(structured.get("policies"), dict) and "basic" in structured["policies"]:
                        policies_map = dict(structured["policies"])
                        policies_map["basic"] = self._augment_basic_policy(policies_map["basic"])
                        structured = {**structured, "policies": policies_map}
                return types.CallToolResult(
                    content=result.content,
                    structured_content=structured,
                    is_error=result.is_error,
                )
            except (OSError, TypeError, ValueError, RuntimeError) as exc:
                return error_result(str(exc))
        if self.broker is None:
            if name not in {"connect_01-list_up", "connect_02-session", "connect_03-start_session", "connect_05-close_session", "script_03-get_execution"}:
                if name in ASSET_TOOLS:
                    return asset_error(name, UNKNOWN_CONNECTION, code="asset_connection_unavailable")
                return error_result(UNKNOWN_CONNECTION, code="connection_unavailable")
            self.broker = self.broker_factory(self.catalog, data=self.data)
        if notify:
            return await self.broker.call(name, arguments, notify=notify)
        return await self.broker.call(name, arguments)

    async def close(self):
        if self.broker is not None:
            await self.broker.close()


def _validate_response_mode(response_mode: str) -> None:
    if response_mode not in (RESPONSE_STRUCTURED_ONLY, RESPONSE_INCLUDE_TEXT):
        raise ValueError(f"Unsupported response_mode: {response_mode!r}")


def format_tool_result(result: types.CallToolResult, *, response_mode: str = RESPONSE_STRUCTURED_ONLY) -> types.CallToolResult:
    """Adapt MCP CallToolResult content blocks for the target client."""
    _validate_response_mode(response_mode)
    if response_mode == RESPONSE_STRUCTURED_ONLY:
        return without_duplicate_text(result)
    structured = result.structured_content
    if structured is None:
        return result
    deduped = without_duplicate_text(result)
    serialized = json.dumps(structured, ensure_ascii=False)
    content = [types.TextContent(type="text", text=serialized), *deduped.content]
    return deduped.model_copy(update={"content": content})


async def serve(catalog: dict, data: Path = DATA, *, response_mode: str = RESPONSE_STRUCTURED_ONLY):
    _validate_response_mode(response_mode)
    broker = SessionAdapter(catalog, data=data)
    schemas = {t.name: t.input_schema for t in broker.tools}

    async def on_list_tools(ctx, params):
        return types.ListToolsResult(tools=broker.list_tools())

    async def on_call_tool(ctx, params):
        token = (ctx.meta or {}).get("progress_token")

        async def notify(elapsed, message):
            await ctx.session.send_progress_notification(progress_token=token, progress=elapsed, message=message)

        result = await broker.call(params.name, params.arguments or {}, notify=notify if token is not None else None)
        return format_tool_result(result, response_mode=response_mode)

    # Send the shared introduction before any tool call. Keep it in instructions
    # too for clients that do not display serverInfo.description.
    server = Server("beyond", version=VERSION, description=DESCRIPTION,
                    instructions=DESCRIPTION + "\n\n" + startup_instructions(),
                    get_tool_input_schema=schemas.get,
                    on_list_tools=on_list_tools, on_call_tool=on_call_tool)
    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        await broker.close()


def main(data: Path = DATA, *, response_mode: str = RESPONSE_STRUCTURED_ONLY):
    _validate_response_mode(response_mode)
    catalog = load_catalog()
    asyncio.run(serve(catalog, data=data, response_mode=response_mode))


def run(*, response_mode: str = RESPONSE_STRUCTURED_ONLY):
    try:
        from desktop_runtime import ensure_desktop_runtime
        ensure_desktop_runtime()
        main(response_mode=response_mode)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"[beyond MCP] {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    run()
