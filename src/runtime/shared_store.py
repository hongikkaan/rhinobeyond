"""Coordinate shared SQLite work and per-call files through public MCP middleware.

StoreGate (`store.lock`) serializes worker startup/shutdown maintenance. Normal
tool calls across different .3dm sessions run concurrently without holding
`store.lock` (SQLite WAL + BEGIN IMMEDIATE + busy_timeout serializes DB writes).
Artifact writes hold a shared `artifacts.lock` lease while folder renames and
rename recovery hold an exclusive `artifacts.lock` lease.
"""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from contextvars import ContextVar
import json
import os
from pathlib import Path
import tempfile
import time
import uuid
from types import MappingProxyType
from almond_mcp.plan.output import PLAN_HANDOFF_FIELDS
from almond_mcp.managed_paths import ASSET_LIBRARY_PATHS, VERBATIM_FIELDS, project_path, relative_output
from almond_mcp.tool_response import error_payload, transform_response, wrapped_json_error
from almond_mcp.public_names import internal_tool_name
from storage_cleanup import (
    DUPLICATE_MARKER, duplicate_removal_settled, plain_descendant, process_identity_alive, remove_owned_tree, rhinocode_settled,
)

import anyio
from fastmcp.server.middleware import Middleware
from fastmcp.tools import ToolResult


from project import (FileLease, LOCK_WAIT_SECONDS, STORAGE_PROTOCOL, serial_gate, read_binding,
                     read_json, verify_process, write_json)
from native_request import RequestBatch


# These reviewed tools use the native bridge and files without reading the
# workspace Plan unless also listed in WORKSPACE_NATIVE_TOOLS.
NATIVE_ONLY_TOOLS = frozenset({
    "execute_rhino_script", "save_rhino_document",
    "get_rhino_context", "get_defined_viewcapture", "get_current_viewcapture", "analyze_block_reculviely",
    "get_objects", "get_object_intersections", "capture_rhino_inspection", "edit_planar_faces",
    "resolve_object_intersection", "export_layouts_pdf", "resolve_plan_section_sources",
    "manipulate_view", "save_named_view",
})
# These native/file tools still need the selected Plan's artifact_dir snapshot.
WORKSPACE_NATIVE_TOOLS = frozenset({"execute_rhino_script",
    "get_defined_viewcapture", "get_current_viewcapture", "capture_rhino_inspection",
    "resolve_object_intersection", "export_layouts_pdf"})
BINDING_TOOLS = frozenset({"worker_state", "get_rhino_execution"})
FILE_TOOLS = frozenset({"execute_rhino_script", "save_rhino_document", "execute_project_python", "export_structural_report",
    "rename_artifact_folder", "set_working",
    "capture_rhino_inspection", "export_layouts_pdf"})
OUTPUT_TOOLS = frozenset({"execute_project_python", "export_structural_report"})
DUPLICATE_OPERATION = "remove_duplicate"
_DUPLICATE_PENDING = "duplicate_removal_pending"
_DUPLICATE_GUIDE = "Wait for it to finish or end the earlier connection normally before continuing."


def writes_artifacts(name, arguments):
    return name in FILE_TOOLS or name in {"get_defined_viewcapture", "get_current_viewcapture", "resolve_object_intersection"}


def capture_file_write(name, arguments):
    return name in {"capture_rhino_inspection", "get_defined_viewcapture", "get_current_viewcapture", "resolve_object_intersection"}


class StoreGate:
    """A cancellable asynchronous wait, or a bounded startup wait, for an OS lease."""
    def __init__(self, storage: str | Path, timeout: float = LOCK_WAIT_SECONDS, *,
                 shared: bool = False, lock_name: str = "store.lock",
                 timeout_message: str = "Another connection is using the shared DB. No operation was started."):
        self.path = Path(storage) / ".sessions" / lock_name
        self.timeout = timeout
        self.shared = shared
        self.timeout_message = timeout_message
        self.lease = None

    def _try_acquire(self) -> bool:
        try:
            self.lease = FileLease(self.path, shared=self.shared)
            return True
        except OSError as exc:
            if exc.errno not in (32, 33):
                raise
            return False

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        while not self._try_acquire():
            if time.monotonic() >= deadline:
                raise TimeoutError(self.timeout_message)
            time.sleep(0.05)
        return self

    async def __aenter__(self):
        deadline = time.monotonic() + self.timeout
        while not self._try_acquire():
            if time.monotonic() >= deadline:
                raise TimeoutError(self.timeout_message)
            await asyncio.sleep(0.05)
        return self

    def close(self):
        if self.lease is not None:
            self.lease.close()
            self.lease = None

    def __exit__(self, *args):
        self.close()

    async def __aexit__(self, *args):
        self.close()


class ArtifactGate(StoreGate):
    """Shared/exclusive OS lease on artifacts.lock.

    Normal artifact writers hold a shared lease so different .3dm sessions can
    write concurrently; folder rename and rename recovery hold an exclusive lease.
    """
    def __init__(self, storage: str | Path, *, shared: bool = True, timeout: float = LOCK_WAIT_SECONDS):
        super().__init__(
            storage,
            timeout=timeout,
            shared=shared,
            lock_name="artifacts.lock",
            timeout_message="Another connection is using the shared artifact folder. No operation was started.",
        )


def validate_artifact_writers(storage: str | Path, *, exclusive: bool = False) -> None:
    """Call under artifacts.lock; persist exclusion even after a worker exits.

    A timed-out transport can deliver a delayed native frame. An idle receipt
    alone is therefore insufficient: require native stop/drain or Rhino exit.
    This is an operation-lifetime barrier, independent of Plan/Step status.

    Under a shared artifacts.lock (normal parallel writers), another live worker's
    in-flight ``state == "running"`` operation—or a RhinoCode-only ``unconfirmed``
    wait (``native_uncertain is False``)—is allowed to proceed concurrently.
    Once a RhinoCode-only execution has settled (``rhinocode_settled``), it no
    longer blocks either shared writers or exclusive folder renames even before
    its owner calls ``script_03-get_execution`` to unlink ``artifact-write.json``.
    Under an exclusive artifacts.lock (folder rename/recovery), any still-running
    or unsettled record must prove completion, drain, or Rhino exit.
    """
    # operation.json is the latest call, including read-only calls made by a
    # replacement worker. Keep unresolved file ownership in a separate record.
    for path in (Path(storage) / ".sessions").glob("*/artifact-write.json"):
        try:
            operation = read_json(path)
        except OSError as exc:
            if exc.errno in (2, 3):
                continue
            raise
        if not operation.get("artifact_write") or operation.get("state") == "completed":
            continue
        session = path.parent

        def snapshot(name):
            try:
                return read_json(session / name)
            except (OSError, ValueError):
                return {}

        ready, native = snapshot("ready.json"), snapshot("native.json")
        token = operation.get("token")
        if token == session.name:
            external_only = (
                operation.get("state") == "unconfirmed"
                and operation.get("native_uncertain") is False
                and operation.get("external_uncertain") is True
            )
            if not exclusive and (operation.get("state") == "running" or external_only):
                if external_only and rhinocode_settled(session):
                    continue
                worker = snapshot("worker.json")
                worker_identity = {
                    "pid": operation.get("worker_pid"),
                    "process_start_ticks": operation.get("worker_start_ticks"),
                }
                if not worker.get("closed") and process_identity_alive(worker_identity) is True:
                    continue
            if ready.get("token") == token and process_identity_alive(ready) is False:
                continue
            if not rhinocode_settled(session):
                raise RuntimeError("An earlier RhinoCode execution has no confirmed completion. "
                                   "Use script_03-get_execution tool to retrieve its outcome before writing artifacts.")
            if external_only:
                continue
            if (native.get("schema") == "almond-native" and native.get("token") == token
                    and native.get("phase") in {"stopped", "faulted"}
                    and native.get("pending") == 0):
                continue
        raise RuntimeError("An earlier artifact write has not confirmed native drain. "
                           "End that connection normally before writing or renaming artifacts; "
                           "no new file operation was started.")


def _model_key(path):
    return os.path.normcase(os.path.normpath(path))


def _object_keys(values):
    identities = set()
    for value in values if isinstance(values, list) else ():
        try:
            identity = uuid.UUID(value)
        except (ValueError, TypeError, AttributeError):
            continue
        if identity.int:
            identities.add(str(identity))
    return identities


class _DuplicateRemovalPending(RuntimeError):
    pass


def validate_duplicate_removals(storage, model_path, identities, *, own_token=None):
    """Check unsettled duplicate-removal markers before a Scene add or another duplicate removal."""
    if not identities:
        return
    model_key = _model_key(model_path)
    for path in (Path(storage) / ".sessions").glob(f"*/{DUPLICATE_MARKER}"):
        try:
            marker = read_json(path)
        except OSError as exc:
            if exc.errno in (2, 3):
                continue
            raise
        if duplicate_removal_settled(path.parent, marker):
            path.unlink(missing_ok=True)
            continue
        if marker["token"] == own_token or (model_key == marker["model_path"] and marker["object_id"] in identities):
            raise _DuplicateRemovalPending("An earlier duplicate removal for this object has no confirmed native completion.")


def output_arguments(name: str, arguments: dict, operation_dir: Path, *, relative_only=False, create=True) -> dict:
    """Fill reviewed public output arguments; explicit output paths retain priority."""
    arguments = dict(arguments)
    fields = {
        "export_structural_report": ("path", operation_dir / "reports" / "structural-validation.md"),
    }
    if name not in fields:
        return arguments
    field, target = fields[name]
    if arguments.get(field) and relative_only:
        target = project_path(arguments[field], base=operation_dir)
    if arguments.get(field) == "" or field not in arguments or relative_only:
        if create and name == "export_structural_report":
            target.parent.mkdir(parents=True, exist_ok=True)
        elif create:
            target.mkdir(parents=True, exist_ok=True)
        arguments[field] = str(target)
    return arguments


def public_result(result, name):
    if name == "project_info" or not os.environ.get("ALMOND_PROJECT_ROOT"):
        return result

    verbatim = VERBATIM_FIELDS.get(name, ())
    if name in {"get_planning", "set_working"}:
        verbatim = PLAN_HANDOFF_FIELDS
    asset_paths = ASSET_LIBRARY_PATHS if name in {
        "search_drawing_assets", "register_drawing_asset", "refresh_asset"
    } else ()

    def convert(value):
        return relative_output(value, verbatim_fields=verbatim, preserve_cross_drive_fields=asset_paths)

    return transform_response(result, convert, text_transform=lambda text:
                              transform_response(text, convert, text_transform=relative_output))


class ProjectRuntime(Middleware):
    """Own one logical operation at a time for this immutable connection generation."""
    def __init__(self, args, binding: dict, locations: dict, *, check_owner=True,
                 queue_timeout: float = LOCK_WAIT_SECONDS):
        self.args = args
        self.binding = dict(binding)
        self.locations = dict(locations)
        self.check_owner = check_owner
        self.queue_timeout = queue_timeout
        self.batch = None
        self.scope = ContextVar("almond_operation_" + args.token, default=None)
        self.work_scope = ContextVar("almond_workspace_" + args.token, default=None)
        self.serial = asyncio.Lock()
        self.worker = read_json(Path(locations["session_dir"]) / "worker.json")
        self.last = {"pending": False, "uncertain": False, "operation_id": None}
        self.unconfirmed = False
        self.workspace = None
        self.operation_active = False
        self.rhinocode = None
        self.rhinocode_wait_cap = None

    def configure_rhinocode_wait(self, wait_cap_seconds=None):
        """External adapters may bound their first reply without changing tools."""
        if self.operation_active:
            raise RuntimeError("Cannot change the wait policy during an active operation.")
        if (wait_cap_seconds is not None and
                (type(wait_cap_seconds) not in (int, float) or not 0 < wait_cap_seconds <= 600)):
            raise ValueError("The runtime wait cap must be positive and at most 600 seconds.")
        self.rhinocode_wait_cap = wait_cap_seconds

    def current_workspace(self):
        """The admitted call's immutable selection; never reopen SQLite at dispatch."""
        work = self.work_scope.get()
        if work is None:
            raise RuntimeError("No active workspace snapshot.")
        return work

    def _official_cli(self):
        if self.rhinocode is None:
            from rhinocode import RhinocodeExecution
            self.rhinocode = RhinocodeExecution(self.binding, self.locations)
        return self.rhinocode

    def rhinocode_availability(self):
        try:
            self._require_rhinocode_fence()
        except (OSError, ValueError, RuntimeError) as exc:
            return {"available": False, "languages": [], "message": str(exc)}
        return self._official_cli().availability()

    def _require_rhinocode_fence(self):
        message = ("This native session does not support the RhinoCode completion fence. "
                   "Load the updated Almond native plug-in and reconnect before using official execution.")
        try:
            native = read_json(Path(self.locations["session_dir"]) / "native.json")
        except (OSError, ValueError) as exc:
            raise RuntimeError(message) from exc
        capabilities = native.get("capabilities")
        capability = capabilities.get("rhinocode_fence") if isinstance(capabilities, dict) else None
        if (native.get("schema") != "almond-native" or native.get("storage_protocol") != STORAGE_PROTOCOL
                or native.get("token") != self.args.token or type(capability) is not int or capability != 1
                or native.get("phase") not in {"listening", "receiving", "queued", "running", "sending"}):
            raise RuntimeError(message)

    def execute_rhinocode(self, script, language, timeout_seconds=60, *, working_directory=None):
        self.validate()
        batch = self.scope.get()
        if batch is None:
            raise RuntimeError("No active operation; no RhinoCode request was sent.")
        self._require_rhinocode_fence()
        native = batch.snapshot()
        if native["native_pending"] or native["native_uncertain"]:
            raise RuntimeError("A native request is not complete; no RhinoCode request was sent.")
        operation_dir = plain_descendant(Path(self.locations["call_root"]) / batch.operation_id,
                                         Path(self.locations["temp"]))
        operation_dir.mkdir(parents=True, exist_ok=True)
        work = self.current_workspace()
        options = {} if working_directory is None else {"working_directory": working_directory}
        return self._official_cli().execute(
            script=script, language=language, timeout_seconds=timeout_seconds,
            operation_id=batch.operation_id, operation_dir=operation_dir,
            register=batch.register_external, artifact_dir=work["artifact_dir"],
            wait_cap_seconds=self.rhinocode_wait_cap, **options)

    def get_rhino_execution(self, request_id="", offset=0, limit=100, include_result=True,
                            include_stdout=False, result_fields=None, include_ids=True):
        result = self._official_cli().get_execution(
            request_id=request_id, offset=offset, limit=limit, include_result=include_result,
            include_stdout=include_stdout, result_fields=result_fields, include_ids=include_ids)
        state = self.completion()
        if (not self.operation_active and self.unconfirmed and self.batch is not None
                and state.get("external_requests") and not state.get("pending")
                and not state.get("uncertain")):
            # Only exact external completion may reconcile external uncertainty.
            # Native acknowledgement loss remains latched in RequestBatch.
            operation_path = Path(self.locations["session_dir"]) / "operation.json"
            operation = read_json(operation_path)
            if (operation.get("token") == self.args.token
                    and operation.get("operation_id") == state.get("operation_id")):
                operation["state"] = "completed"
                operation.pop("native_uncertain", None)
                operation.pop("external_uncertain", None)
                write_json(operation_path, operation)
                if operation.get("artifact_write"):
                    operation_path.with_name("artifact-write.json").unlink(missing_ok=True)
            else:
                raise RuntimeError("Execution recovery does not match the owned operation.")
            self.unconfirmed = False
            self.last = state
        if isinstance(result, dict):
            result["runtime_completion"] = {key: state.get(key) for key in (
                "operation_id", "pending", "uncertain", "native_pending", "native_uncertain",
                "external_pending", "external_uncertain")}
        return result

    def validate(self):
        current, _ = read_binding(self.args.session, self.args.token)
        if current != self.binding:
            raise RuntimeError('This connection changed. Reconnect before another operation.')
        if self.check_owner:
            verify_process(current)
        if self.unconfirmed:
            raise RuntimeError('The previous native result is unconfirmed. Disconnect and inspect that Rhino before reconnecting.')

    def send(self, sender, payload_bytes: bytes, *positional, **keywords) -> str:
        self.validate()
        batch = self.scope.get()
        if batch is None:
            raise RuntimeError("No active operation; no native request was sent.")
        request = json.loads(payload_bytes)
        if request.get("type") == "execute" and self.workspace is not None:
            work = self.current_workspace()
            request["project_root"] = self.locations["project_dir"]
            request["artifact_dir"] = work["artifact_dir"]
            payload_bytes = json.dumps(request).encode("utf-8")
        removal = request.get("type") == "intersection_resolve" and request.get("operation") == DUPLICATE_OPERATION
        marker_path = None
        if removal:
            target = request.get("trim")
            identities = _object_keys([target.get("object_id")] if isinstance(target, dict) else [])
            if not identities:
                raise ValueError("Duplicate removal requires a valid target object ID.")
            model_path = _model_key(self.locations["model_path"])
            try:
                validate_duplicate_removals(self.locations["storage"], model_path, identities, own_token=self.args.token)
            except _DuplicateRemovalPending as exc:
                return json.dumps({**error_payload(f"{exc} {_DUPLICATE_GUIDE}", error_code=_DUPLICATE_PENDING),
                                   "mutation_state": "not_started"})
            object_id = next(iter(identities))

        def owned_sender(payload, *args, **kwargs):
            nonlocal marker_path
            # BoundBridge validates the operation's existing scratch directory.
            # Create it only after RequestBatch admits this frame, so an ended
            # operation retained by a background task cannot recreate its files.
            operation_dir = plain_descendant(Path(self.locations["call_root"]) / batch.operation_id,
                                             Path(self.locations["temp"]))
            operation_dir.mkdir(parents=True, exist_ok=True)
            if removal:
                marker_path = self._record_duplicate_removal(model_path, object_id, json.loads(payload))
            return sender(payload, *args, **kwargs)

        response = batch.call(owned_sender, payload_bytes, *positional, **keywords)
        if marker_path is not None:
            # RequestBatch has verified the exact native reply before returning.
            try:
                marker_path.unlink(missing_ok=True)
            except OSError:
                pass  # A later store admission can confirm the same native receipt.
        return response

    def _record_duplicate_removal(self, model_path, object_id, envelope):
        # Publish atomically before native dispatch so any concurrent or later
        # Scene admission on the same model/object observes the pending removal.
        marker = Path(self.locations["session_dir"]) / DUPLICATE_MARKER
        write_json(marker, {
            "schema": "almond-duplicate-removal", "storage_protocol": STORAGE_PROTOCOL,
            "token": self.args.token, "model_path": model_path, "object_id": object_id,
            "operation_id": envelope["operation_id"], "request_id": envelope["request_id"],
            "rhino": {key: self.binding[key] for key in ("pid", "process_start_ticks")},
        })
        return marker

    async def _completion(self, operation_id: str, batch):
        state = batch.finish()
        minimum_sequence = state["native_sequence"]
        receipt_path = Path(self.locations["session_dir"]) / "native.json"
        deadline = time.monotonic() + 2.0
        receipt = None
        while True:
            try:
                candidate = read_json(receipt_path)
                if (candidate.get("schema") == "almond-native"
                        and candidate.get("token") == self.args.token
                        and candidate.get("operation_id") == operation_id
                        and candidate.get("sequence", 0) >= minimum_sequence):
                    receipt = candidate
            except (FileNotFoundError, OSError, ValueError):
                pass
            if receipt and receipt.get("pending") == 0:
                break
            if minimum_sequence == 0 or time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.02)
        native_pending = bool(state["native_pending"] or (receipt and receipt.get("pending", 0)))
        # Every forwarded frame must have its own matching native acknowledgement.
        # A prior frame's idle receipt cannot certify a delayed later frame.
        native_uncertain = (state["native_uncertain"] or native_pending or (minimum_sequence > 0 and not receipt)
                     or bool(receipt and receipt.get("completion_status") not in ("completed", "rejected", "failed")))
        pending = native_pending or state["external_pending"]
        uncertain = native_uncertain or state["external_uncertain"]
        return {"pending": pending, "uncertain": uncertain, "operation_id": operation_id,
                "native_pending": native_pending, "native_uncertain": native_uncertain,
                "external_pending": state["external_pending"], "external_uncertain": state["external_uncertain"],
                "external_requests": state["external_requests"], "native": receipt, "transport": state}

    def completion(self) -> dict:
        value = dict(self.last)
        if self.batch is not None and (value.get("uncertain") or self.operation_active):
            state = self.batch.snapshot()
            native_pending = bool(value.get("native_pending") or state["native_pending"])
            native_uncertain = bool(value.get("native_uncertain") or state["native_uncertain"])
            try:
                native = read_json(Path(self.locations["session_dir"]) / "native.json")
                if (native.get("schema") == "almond-native" and native.get("token") == self.args.token
                        and native.get("operation_id") == value.get("operation_id")
                        and native.get("sequence", 0) >= state["native_sequence"]):
                    unacknowledged = any(not item["acknowledged"] for item in state["requests"])
                    # Losing a socket cannot certify a still-queued Rhino
                    # command. Missing acknowledgements require native stop/drain.
                    native_pending = bool(native.get("pending")) or (
                        unacknowledged and native.get("phase") not in ("stopped", "faulted"))
                    native_pending = bool(state["native_pending"] or native_pending)
                    value["native"] = native
            except (OSError, ValueError, TypeError):
                pass  # Preserve the last known pending state when it cannot be refreshed.
            value.update(pending=bool(self.operation_active or native_pending or state["external_pending"]),
                         uncertain=bool(native_uncertain or state["external_uncertain"]),
                         native_pending=native_pending, native_uncertain=native_uncertain,
                         external_pending=state["external_pending"], external_uncertain=state["external_uncertain"],
                         external_requests=state["external_requests"], operation_active=self.operation_active,
                         transport=state)
        return value

    @staticmethod
    async def _settle(coroutine):
        """Finish owned work despite repeated raw Task.cancel; report caller cancellation."""
        work = asyncio.create_task(coroutine)
        cancellation = None
        while not work.done():
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError as exc:
                if work.cancelled():
                    raise
                cancellation = exc
            except BaseException:
                break
        try:
            result = work.result()
        except BaseException as exc:
            if cancellation is not None:
                raise cancellation from exc
            raise
        return result, cancellation

    async def _run_to_completion(self, context, call_next):
        result, cancellation = await self._settle(call_next(context))
        if cancellation is not None:
            raise cancellation
        return result

    async def _finish_operation(self, operation_id, batch, operation_path, operation):
        self.last = await self._completion(operation_id, batch)
        if operation.get("caller_request_id"):
            self.last["caller_request_id"] = operation["caller_request_id"]
        self.unconfirmed = self.last["uncertain"]
        operation["state"] = "unconfirmed" if self.unconfirmed else "completed"
        if self.unconfirmed:
            operation["native_uncertain"] = bool(self.last.get("native_uncertain", True))
            operation["external_uncertain"] = bool(self.last.get("external_uncertain", False))
        write_json(operation_path, operation)
        if operation["artifact_write"]:
            write_json(operation_path.with_name("artifact-write.json"), operation)

    async def on_call_tool(self, context, call_next):
        name = internal_tool_name(context.message.name)
        if name == "get_rhino_execution":
            async with serial_gate(self.serial, self.queue_timeout):
                return await call_next(context)
        if name in BINDING_TOOLS:
            return await call_next(context)
        async with AsyncExitStack() as admission:
            try:
                await admission.enter_async_context(serial_gate(self.serial, self.queue_timeout))
                self.validate()
                await anyio.lowlevel.checkpoint()
                if name == "add_scene_objects":
                    arguments = context.message.arguments or {}
                    validate_duplicate_removals(self.locations["storage"], self.locations["model_path"],
                                                _object_keys(arguments.get("object_ids")))
            except _DuplicateRemovalPending as exc:
                # The existing Scene error shape carries recovery guidance in message.
                body = error_payload(f"{exc} {_DUPLICATE_GUIDE}", error_code=_DUPLICATE_PENDING)
                return wrapped_json_error(json.dumps(body))
            except (OSError, RuntimeError) as exc:
                if not context.message.name.startswith("asset_"):
                    raise
                body = error_payload(str(exc), error_code="asset_request_not_started")
                if name == "place_drawing_asset":
                    body.update(mutation_applied=False, mutation_state="not_started")
                elif name in {"register_drawing_asset", "refresh_asset"}:
                    body["registration_applied"] = False
                return ToolResult(content=[], structured_content=body, is_error=True)

            artifact_write = writes_artifacts(name, context.message.arguments or {})
            exclusive_artifacts = (
                name == "rename_artifact_folder"
                or (Path(self.locations["storage"]) / "workspace-rename.json").exists()
            )
            artifact_gate = ArtifactGate(
                self.locations["storage"],
                shared=not exclusive_artifacts,
                timeout=self.queue_timeout,
            )
            save_error = ""
            try:
                if artifact_write or exclusive_artifacts:
                    try:
                        await artifact_gate.__aenter__()
                        validate_artifact_writers(self.locations["storage"], exclusive=exclusive_artifacts)
                    except (OSError, RuntimeError, TimeoutError) as exc:
                        artifact_gate.close()
                        if not capture_file_write(name, context.message.arguments or {}):
                            raise
                        # File persistence is optional to a successful image observation.
                        # Leave unsafe artifact ownership untouched and return the PNG.
                        save_error = str(exc)
                        artifact_write = False
                return await self._owned_call(context, call_next, name, artifact_write, save_error)
            finally:
                artifact_gate.close()

    def _prepare_arguments(self, name, args, operation_dir, capture_save_error, work):
        """Validate paths before an operation, file creation or native dispatch."""
        if self.workspace is not None and name in {"execute_project_python", "execute_rhino_script"}:
            work = self.workspace.script_output(work)
            if not work["artifact_dir"] and name == "execute_project_python":
                raise ValueError(
                    "No active working Plan on this connection. Select one with plan_03-set_working tool before running project Python."
                )
        is_capture_file_write = capture_file_write(name, args)
        if work["artifact_dir"] and (name in {"execute_project_python", "execute_rhino_script"} or is_capture_file_write):
            try:
                # Rhino scripts may write through ManagedFiles.Output; reject legacy Plan paths before dispatch.
                self.workspace.artifact_path(work)
            except ValueError as exc:
                if not is_capture_file_write:
                    raise
                # A legacy Plan path prevents persistence, never the PNG observation.
                capture_save_error = capture_save_error or str(exc)
        if name in OUTPUT_TOOLS:
            artifact_dir = self.workspace.artifact_path(work) if self.workspace is not None else operation_dir
            args = output_arguments(name, args, artifact_dir, relative_only=self.workspace is not None, create=False)
        if self.workspace is not None and name == "register_drawing_asset":
            for field in ("source_3dm", "preparation_job"):
                if args.get(field):
                    args[field] = str(project_path(args[field], base=Path(self.locations["project_dir"])))
        return args, work, capture_save_error

    async def _owned_call(self, context, call_next, name, artifact_write, capture_save_error):
        operation_id = uuid.uuid4().hex
        operation_dir = Path(self.locations["call_root"]) / operation_id
        args = dict(context.message.arguments or {})
        # FastMCP rebuilds the tool middleware message and retains only version
        # metadata there. The public request context owns the original wire meta.
        server_context = getattr(context, "fastmcp_context", None)
        request_context = getattr(server_context, "request_context", None)
        meta = (getattr(request_context, "meta", None) if request_context is not None
                else getattr(context.message, "meta", None)) or {}
        caller_request_id = meta.get("almond/caller_request_id") if isinstance(meta, dict) else None
        if caller_request_id is not None:
            if (not isinstance(caller_request_id, str) or len(caller_request_id) != 32
                    or any(char not in "0123456789abcdef" for char in caller_request_id)):
                raise ValueError("Invalid internal caller request identity; no operation was started.")
        try:
            # Plan mutations own their selection recovery and must run their guards first.
            selection = (self.workspace.current() if self.workspace is not None and
                         name not in {"set_working", "update_planning"} and
                         (name not in NATIVE_ONLY_TOOLS or name in WORKSPACE_NATIVE_TOOLS)
                         else {"artifact_dir": ""})
            args, work, capture_save_error = self._prepare_arguments(name, args, operation_dir, capture_save_error, selection)
        except ValueError as exc:
            # Known pre-dispatch input rejection is a tool error. Transport,
            # ownership and uncertain completion errors still propagate/fence.
            value = error_payload(str(exc), error_code="invalid_arguments")
            return ToolResult(content=[], structured_content=value, is_error=True)
        if name == "export_structural_report" and args.get("path"):
            Path(args["path"]).parent.mkdir(parents=True, exist_ok=True)
        if name == "execute_project_python":
            operation_dir.mkdir(parents=True, exist_ok=False)
        # Bound document expectations are supplied internally. Optional
        # public arguments remain available to standalone consumers.
        if self.workspace is not None and name in {"analyze_block_reculviely", "upsert_ontological_holon",
                    "sync_ontological_holon", "list_ontological_holons",
                    "change_ontological_holon_membership"} and not args.get("expected_model_path"):
            args["expected_model_path"] = self.locations["model_path"]
        message = context.message.model_copy(update={"arguments": args})
        operation_path = Path(self.locations["session_dir"]) / "operation.json"
        operation = {
            "schema": "almond-operation", "storage_protocol": 2,
            "token": self.args.token, "operation_id": operation_id,
            "worker_pid": self.worker["pid"],
            "worker_start_ticks": self.worker["process_start_ticks"],
            "temp": str(operation_dir), "state": "running",
            "artifact_write": artifact_write,
        }
        if caller_request_id:
            operation["caller_request_id"] = caller_request_id
        write_json(operation_path, operation)
        if operation["artifact_write"]:
            write_json(operation_path.with_name("artifact-write.json"), operation)
        self.last = {"pending": True, "uncertain": False, "operation_id": operation_id}
        if caller_request_id:
            self.last["caller_request_id"] = caller_request_id
        self.operation_active = True
        previous = {key: os.environ.get(key) for key in (
            "TEMP", "TMP", "TMPDIR", "ALMOND_ARTIFACT_DIR", "ALMOND_CAPTURE_ROOT",
            "ALMOND_CAPTURE_SAVE_ERROR")}
        old_tempdir = tempfile.tempdir
        batch = RequestBatch(self.args.token, operation_id)
        self.batch = batch
        scope_token = self.scope.set(batch)
        work_token = self.work_scope.set(MappingProxyType(dict(work)))
        # A cancelled caller must not release SQLite/TEMP ownership while
        # an offloaded original function is still running.
        with anyio.CancelScope(shield=True):
            try:
                for key in ("TEMP", "TMP", "TMPDIR"):
                    os.environ[key] = str(operation_dir)
                os.environ["ALMOND_ARTIFACT_DIR"] = work["artifact_dir"]
                os.environ["ALMOND_CAPTURE_ROOT"] = str(Path(self.locations["call_root"]) / "captures")
                os.environ["ALMOND_CAPTURE_SAVE_ERROR"] = capture_save_error
                tempfile.tempdir = str(operation_dir)
                return public_result(await self._run_to_completion(context.copy(message=message), call_next), name)
            finally:
                cleanup_cancellation = None
                try:
                    _, cleanup_cancellation = await self._settle(
                        self._finish_operation(operation_id, batch, operation_path, operation))
                except BaseException:
                    self.unconfirmed = True
                    self.last = {"pending": True, "uncertain": True, "operation_id": operation_id}
                    if caller_request_id:
                        self.last["caller_request_id"] = caller_request_id
                    batch.seal()
                    raise
                finally:
                    self.operation_active = False
                    self.scope.reset(scope_token)
                    self.work_scope.reset(work_token)
                    tempfile.tempdir = old_tempdir
                    for key, value in previous.items():
                        if value is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = value
                if not self.unconfirmed:
                    if operation["artifact_write"]:
                        operation_path.with_name("artifact-write.json").unlink(missing_ok=True)
                    if not batch.snapshot()["retain_files"]:
                        remove_owned_tree(operation_dir, Path(self.locations["temp"]))
                if cleanup_cancellation is not None:
                    raise cleanup_cancellation
