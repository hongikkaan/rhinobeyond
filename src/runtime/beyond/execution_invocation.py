"""Own one external invocation's admission, wait and exact result recovery.

The connection broker chooses a connection and owns its lifetime. This owner
never discovers, attaches, detaches, launches or replays a Rhino operation.
ProjectRuntime remains the authority for native and retained CLI completion.
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
import json
from pathlib import Path
from uuid import uuid4

import mcp_types as types
from rhinobeyond.plan.workspace import CLEANUP_UNKNOWN, TEMP_CLEANUP_FAILED
from rhinobeyond.tool_declarations import public_result
from rhinobeyond.tool_response import error_payload
from project import STORAGE_PROTOCOL, read_json
from shared_store import READ_ONLY_RECONCILIATION_TOOLS, _NATIVE_DRAINED_READ_ONLY_MESSAGE
from storage_cleanup import rhinocode_settled


SCRIPT_TOOLS = frozenset({"script_01-run_project_python", "script_02-run_rhino"})
GET_EXECUTION = "script_03-get_execution"
SET_WORKING = "plan_03-set_working"
RECOVERY_TIMEOUT = 10.0


def json_result(value: dict, name: str = "") -> types.CallToolResult:
    value = public_result(name, value) if name else value
    return types.CallToolResult(content=[], structured_content=value)


def error_result(message: str, *, code="tool_call_failed") -> types.CallToolResult:
    return types.CallToolResult(content=[], structured_content=error_payload(message, error_code=code), is_error=True)


def result_dict(result: types.CallToolResult) -> dict:
    if result.is_error:
        raise RuntimeError("RhinoBeyond worker state is unavailable.")
    value = result.structured_content
    if value is None:
        raw_text = next((c.text for c in result.content if c.type == "text"), None)
        if not raw_text or not raw_text.strip():
            raise RuntimeError("RhinoBeyond worker returned an empty response.")
        try:
            value = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"RhinoBeyond worker returned invalid JSON response: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Invalid RhinoBeyond worker state.")
    return value


def _identity(value):
    return (isinstance(value, str) and len(value) == 32
            and all(char in "0123456789abcdef" for char in value))


def _native_drained_for_binding(binding: dict, token: str) -> bool:
    session_dir = binding.get("session_dir") if isinstance(binding, dict) else None
    if not session_dir:
        return False
    try:
        native = read_json(Path(session_dir) / "native.json")
    except (OSError, ValueError, TypeError):
        return False
    return (
        isinstance(native, dict)
        and native.get("schema") == "rhinobeyond-native"
        and native.get("storage_protocol") == STORAGE_PROTOCOL
        and native.get("token") == token
        and type(native.get("pending")) is int
        and native["pending"] == 0
        and native.get("phase") == "listening"
    )


@dataclass
class Invocation:
    abandoned: bool = False
    worker_dispatched: bool = False
    worker_result: types.CallToolResult | None = None


@dataclass(frozen=True)
class Reservation:
    """Pair control calls by ID. A timeout keeps the reservation until proven recovery."""

    conn: object
    request_id: str

    async def end(self):
        await self.conn.control.request("end", session_token=self.conn.token, request_id=self.request_id)
        self.conn.in_flight = False

    async def admit(self, invocation, deadline, check_binding):
        conn = self.conn
        conn.in_flight = True
        await conn.control.request("begin", session_token=conn.token, request_id=self.request_id)
        admitted = False
        try:
            if conn.watch_again and not invocation.abandoned and not conn.closing and conn.state == "ready":
                conn.watch_again = False
                await check_binding(conn)
            admitted = (not invocation.abandoned and not conn.closing and conn.state == "ready"
                        and (deadline is None or asyncio.get_running_loop().time() < deadline))
            return admitted
        finally:
            if not admitted:
                await self.end()


class ExecutionInvocations:
    """Operate an already selected connection through narrow lifecycle ports."""

    def __init__(self, *, call_timeout, queue_timeout, reject_pending_close, check_binding, read_execution):
        self.call_timeout, self.queue_timeout = call_timeout, queue_timeout
        self.reject_pending_close, self.check_binding = reject_pending_close, check_binding
        self.read_execution = read_execution

    async def _fail(self, conn, reason):
        if not conn.closing:
            conn.state, conn.reason = "unconfirmed", reason
        with suppress(Exception):
            await conn.control.request("fail", session_token=conn.token, reason=reason[:300])

    @staticmethod
    def _cli_only(state):
        return (bool(state.get("external_requests")) and state.get("native_uncertain") is False
                and not state.get("native_pending"))

    @staticmethod
    def _current(state, caller_request_id):
        return (state.get("caller_request_id") == caller_request_id
                and _identity(state.get("operation_id")))

    def _retain_current(self, reservation, state, scripted):
        if state is None or not self._cli_only(state):
            return False
        if scripted and not self._current(state, reservation.request_id):
            return False
        return self._retain_cli(reservation.conn, reservation.request_id)

    def _temp_receipt(self, result, state, reservation_id):
        if (state.get("native_uncertain") is not True or state.get("operation_active") is not False
                or not self._current(state, reservation_id)):
            return False
        body = result.structured_content
        if not isinstance(body, dict):
            return False
        return (body.get("status") == "error" and body.get("error_code") == TEMP_CLEANUP_FAILED
                and body.get("cleanup_state") == CLEANUP_UNKNOWN and body.get("changed") is True
                and body.get("requires_reconciliation") is True
                and body.get("working") is True)

    @staticmethod
    def _retain_cli(conn, reservation_id):
        if conn.closing:
            return False
        conn.state = "recovering"
        conn.reason = "RhinoCode outcome is being tracked. Read script_03-get_execution tool; do not repeat the work."
        conn.recovery_request_id = reservation_id
        conn.in_flight = True
        return True

    @staticmethod
    def _observe_task(task):
        if not task.cancelled():
            task.exception()  # A returned pending response must not orphan a late transport error.

    async def _read(self, conn, arguments, *, operation_id=None):
        options = {} if operation_id is None else {"operation_id": operation_id}
        return await asyncio.wait_for(asyncio.to_thread(
            self.read_execution, conn.binding, arguments, **options), RECOVERY_TIMEOUT)

    async def _pending_result(self, conn, name, reservation_id):
        state = await asyncio.wait_for(conn.worker.state(), RECOVERY_TIMEOUT)
        if (not self._current(state, reservation_id) or not self._cli_only(state)
                or conn.closing):
            raise RuntimeError("No current CLI-only execution evidence is available.")
        requests = state.get("external_requests")
        if not isinstance(requests, list) or len(requests) != 1:
            raise RuntimeError("The current operation has no unique RhinoCode request.")
        request = requests[0]
        if (not isinstance(request, dict) or not _identity(request.get("request_id"))
                or request.get("operation_id", state["operation_id"]) != state["operation_id"]):
            raise RuntimeError("RhinoCode request identity does not match the current operation.")
        request_id = request["request_id"]
        # register_external precedes publish: an in-memory ID is not evidence
        # until the existing recovery reader validates the durable exact file.
        value = await self._read(conn, {"request_id": request_id, "include_diagnostics": True},
                                 operation_id=state["operation_id"])
        if value.get("request_id") != request_id:
            raise RuntimeError("The retained execution returned a different request identity.")
        if not self._retain_cli(conn, reservation_id):
            raise RuntimeError("The connection closed while execution evidence was being read.")
        conn.recovery_execution_id = request_id
        value["connection_state"] = conn.state
        value["message"] = (
            "The first response wait ended. The original operation is retained. "
            f"Read script_03-get_execution tool with request_id={request_id}. "
            "For beyond, also pass the original connection_id. Do not repeat the Rhino work.")
        if not value.get("completed"):
            value["timed_out"] = True
        return json_result(value, name)

    async def _read_disconnected(self, conn, arguments):
        value = await self._read(conn, arguments)
        value.update(connection_state=conn.state, requires_reconnect=True)
        return json_result(value, GET_EXECUTION)

    async def recover_execution(self, conn, arguments):
        active_call = conn.retained_call is not None and not conn.retained_call.done()
        state = None
        if conn.retained_call is not None:
            try:
                state = await asyncio.wait_for(conn.worker.state(), RECOVERY_TIMEOUT)
            except Exception:
                return await self._read_disconnected(conn, arguments)
            if active_call or state.get("operation_active"):
                # script03 in the worker shares the running tool's serial gate.
                # Files can be observed without releasing its TEMP/DB ownership.
                requested = dict(arguments)
                if not requested.get("request_id") and conn.recovery_execution_id:
                    requested["request_id"] = conn.recovery_execution_id
                value = await self._read(conn, requested)
                value["connection_state"] = conn.state
                if state.get("native_uncertain"):
                    value["requires_reconnect"] = True
                return json_result(value, GET_EXECUTION)
        try:
            result = await asyncio.wait_for(conn.worker.call(GET_EXECUTION, arguments), RECOVERY_TIMEOUT)
            value = result_dict(result)
            state = await asyncio.wait_for(conn.worker.state(), RECOVERY_TIMEOUT)
        except Exception:
            return await self._read_disconnected(conn, arguments)
        settled_call = conn.retained_call is None or conn.retained_call.done()
        if (conn.state == "recovering" and not conn.closing and settled_call
                and not state.get("operation_active") and not state.get("pending")
                and not state.get("uncertain") and state.get("native_uncertain") is False):
            try:
                await self.check_binding(conn)
                if conn.closing or conn.state != "recovering":
                    raise RuntimeError("Connection changed while recovery was checking the binding.")
                await Reservation(conn, conn.recovery_request_id).end()
                if not conn.closing and conn.state == "recovering":
                    conn.state, conn.reason = "ready", ""
                    conn.recovery_request_id = ""
                    conn.recovery_execution_id = ""
                    conn.retained_call = None
            except Exception as exc:
                await self._fail(conn, str(exc))
                value["requires_reconnect"] = True
        value["connection_state"] = conn.state
        if state.get("native_uncertain") or conn.closing:
            value["requires_reconnect"] = True
        return json_result(value, GET_EXECUTION)

    async def _can_reconcile_unconfirmed(self, conn) -> bool:
        if conn.closing or conn.state != "unconfirmed":
            return False
        if conn.retained_call is not None and not conn.retained_call.done():
            return False
        if not _native_drained_for_binding(conn.binding, conn.token):
            return False
        session_dir = conn.binding.get("session_dir") if isinstance(conn.binding, dict) else None
        if session_dir and not rhinocode_settled(Path(session_dir)):
            return False
        try:
            status = await asyncio.wait_for(
                conn.control.request("status", session_token=conn.token), RECOVERY_TIMEOUT
            )
        except Exception:
            return False
        if (not isinstance(status, dict)
                or status.get("state") != "connected"
                or status.get("reason")
                or status.get("pending", 0) != 0):
            return False
        if conn.worker is not None:
            try:
                worker_state = await asyncio.wait_for(conn.worker.state(), RECOVERY_TIMEOUT)
            except Exception:
                return False
            if (not isinstance(worker_state, dict)
                    or worker_state.get("operation_active")
                    or worker_state.get("native_pending")
                    or worker_state.get("external_pending")
                    or worker_state.get("external_uncertain")):
                return False
        return True

    async def try_reconcile_unconfirmed(self, conn) -> bool:
        if not await self._can_reconcile_unconfirmed(conn):
            return False
        if not conn.closing and conn.state == "unconfirmed":
            conn.state, conn.reason = "ready", ""
            conn.in_flight = False
            conn.recovery_request_id = ""
            conn.recovery_execution_id = ""
            conn.retained_call = None
            return True
        return False

    async def invoke(self, conn, name, arguments, invocation):
        return await self._invoke_queued(conn, name, arguments, invocation)

    async def _invoke_queued(self, conn, name, arguments, invocation):
        from project import serial_gate
        # The outer first-response budget includes admission/control time for
        # scripts. The separate bounded evidence reads have ample margin to600.
        deadline = asyncio.get_running_loop().time() + self.call_timeout if name in SCRIPT_TOOLS else None
        async with serial_gate(conn.lock, self.queue_timeout):
            if name != GET_EXECUTION:
                self.reject_pending_close(conn.binding)
            return await self.invoke_locked(conn, name, arguments, invocation, deadline=deadline)

    async def invoke_locked(self, conn, name, arguments, invocation, *, deadline=None):
        if name == GET_EXECUTION:
            if conn.closing:
                return await self._read_disconnected(conn, arguments)
            return await self.recover_execution(conn, arguments)
        if invocation.abandoned:
            raise RuntimeError("Caller stopped while this request was queued. No Rhino request was sent.")
        if conn.closing or conn.state != "ready":
            if not conn.closing and conn.state == "unconfirmed":
                from rhinobeyond.public_names import internal_tool_name

                if internal_tool_name(name) in READ_ONLY_RECONCILIATION_TOOLS:
                    await self.try_reconcile_unconfirmed(conn)
                elif await self._can_reconcile_unconfirmed(conn):
                    raise RuntimeError(_NATIVE_DRAINED_READ_ONLY_MESSAGE)
            if conn.closing or conn.state != "ready":
                if conn.state == "recovering" and not conn.closing:
                    request = f" request_id={conn.recovery_execution_id}" if conn.recovery_execution_id else ""
                    raise RuntimeError(
                        f"Connection is recovering. Read script_03-get_execution tool with the original connection_id{request}. "
                        "Do not send _Cancel or retry the operation while its outcome is pending.")
                raise RuntimeError(f"Connection is {conn.state}: {conn.reason}. Inspect Rhino before reconnecting.")
        scripted = name in SCRIPT_TOOLS
        if scripted and deadline is None:
            deadline = asyncio.get_running_loop().time() + self.call_timeout
        reservation = Reservation(conn, uuid4().hex)
        try:
            admitted = await reservation.admit(invocation, deadline, self.check_binding)
        except BaseException as exc:
            await self._fail(conn, str(exc) or "Rhino reservation could not be confirmed.")
            raise
        if not admitted:
            raise RuntimeError("Caller stopped or its first-response budget expired before Rhino execution began.")

        invocation.worker_dispatched = True
        reservation_id = reservation.request_id
        try:
            if scripted:
                result, retained = await self._wait_for_script(reservation, name, arguments, deadline)
                if retained:
                    return result
            else:
                identity = ({"caller_request_id": reservation_id}
                            if name == SET_WORKING and arguments.get("cleanup_temp") else {})
                result = await asyncio.wait_for(conn.worker.call(name, arguments, **identity), self.call_timeout)
            invocation.worker_result = result
            state = await conn.worker.state()
            if state.get("pending") or state.get("uncertain"):
                if self._retain_current(reservation, state, scripted):
                    return result
                reason = "Rhino execution outcome is unconfirmed. Do not repeat the operation automatically."
                # Fence Rhino even when this call's worker reply proves the Plan selection save.
                if name == SET_WORKING and self._temp_receipt(result, state, reservation_id):
                    await self._fail(conn, reason)
                    return result
                raise RuntimeError(reason)
            if invocation.abandoned and self._cli_only(state) and not conn.closing:
                self._retain_cli(conn, reservation_id)
                return result
            await reservation.end()
            if scripted:
                conn.retained_call = None
            return result
        except BaseException as exc:
            state = None
            if not conn.closing:
                with suppress(Exception):
                    state = await conn.worker.state()
            if self._retain_current(reservation, state, scripted):
                raise RuntimeError(conn.reason) from exc
            await self._fail(conn, str(exc) or "Caller canceled while Rhino might still be executing.")
            raise

    async def _wait_for_script(self, reservation, name, arguments, deadline):
        """Return (reply, retained). Never start another task to recover a late reply."""
        conn = reservation.conn
        task = asyncio.create_task(conn.worker.call(name, arguments, caller_request_id=reservation.request_id))
        task.add_done_callback(self._observe_task)
        conn.retained_call = task
        try:
            result = await asyncio.wait_for(asyncio.shield(task),
                                            max(0, deadline - asyncio.get_running_loop().time()))
            return result, False
        except TimeoutError:
            if not task.done():
                try:
                    return await self._pending_result(conn, name, reservation.request_id), True
                except Exception as exc:
                    if not task.done():
                        reason = ("The first response wait ended, but exact current execution recovery is unavailable. "
                                  "The outcome is unknown; do not repeat the Rhino work. " + str(exc))
                        await self._fail(conn, reason)
                        return error_result(reason), True
            return task.result(), False
