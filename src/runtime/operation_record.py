"""Worker-owned evidence for a serialized operation within one connection generation.

The current operation also changes on reads. Only an artifact writer owns the
separate marker, which outlives the call if completion remains uncertain.
"""
from pathlib import Path

from metadata_io import publish_owned, read_snapshot
from project import STORAGE_PROTOCOL


class OperationRecord:
    def __init__(self, session_dir, token, worker):
        self.path = Path(session_dir) / "operation.json"
        self.marker = self.path.with_name("artifact-write.json")
        self.token = token
        self.worker = worker

    def _publish(self, operation):
        publish_owned(self.path, operation, retry_replace=True)
        if operation["artifact_write"]:
            publish_owned(self.marker, operation, retry_replace=True)

    def begin(self, operation_id, model_path, directory, artifact_write, caller_request_id):
        operation = {
            "schema": "rhinobeyond-operation", "storage_protocol": STORAGE_PROTOCOL,
            "token": self.token, "operation_id": operation_id, "model_path": model_path,
            "worker_pid": self.worker["pid"], "worker_start_ticks": self.worker["process_start_ticks"],
            "temp": str(directory), "state": "running", "artifact_write": artifact_write,
        }
        if caller_request_id:
            operation["caller_request_id"] = caller_request_id
        self._publish(operation)
        return operation

    def finish(self, operation, evidence):
        if (operation["token"] != self.token or operation["operation_id"] != evidence["operation_id"]
                or operation.get("caller_request_id") != evidence.get("caller_request_id")):
            raise RuntimeError("Completion does not match the owned operation.")
        final = dict(operation, state="unconfirmed" if evidence["uncertain"] else "completed")
        if evidence["uncertain"]:
            final["native_uncertain"] = bool(evidence.get("native_uncertain", True))
            final["external_uncertain"] = bool(evidence.get("external_uncertain", False))
        self._publish(final)

    def current(self, operation_id, *, native_drain=False):
        """Read only this generation's matching evidence, never another operation's."""
        record = read_snapshot(self.path)
        if (isinstance(record, dict) and record.get("token") == self.token
                and (record.get("operation_id") == operation_id or (native_drain and not operation_id))):
            return record
        return None

    def reconcile(self, operation_id, *, native_drain=False):
        try:
            record = self.current(operation_id, native_drain=native_drain)
        except (OSError, ValueError):
            if native_drain:
                return  # Native drain can release the memory fence without a file.
            raise
        if record is None:
            if native_drain:
                return  # Never overwrite another operation after a proven drain.
            raise RuntimeError("Execution recovery does not match the owned operation.")
        record["state"] = "completed"
        record.pop("native_uncertain", None)
        record.pop("external_uncertain", None)
        publish_owned(self.path, record, retry_replace=True)
        self.release_marker(record)

    def release_marker(self, operation):
        if operation.get("artifact_write"):
            self.marker.unlink(missing_ok=True)
