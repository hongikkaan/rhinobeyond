"""Exercise Windows snapshot publication on disposable files, without a document."""

import json
import os
import sys
from types import SimpleNamespace
from uuid import UUID

import pytest

import metadata_io
from project import read_json, write_json


@pytest.mark.skipif(sys.platform != "win32", reason="Windows MAX_PATH")
def test_retained_receipt_fits_when_only_stage_crosses_max_path(tmp_path):
    path = tmp_path / "complete.json"
    padding = 232 - len(str(path).encode("utf-16-le")) // 2
    directory = tmp_path / ("한" * max(1, padding))
    directory.mkdir()
    path = directory / "complete.json"
    write_json(path, {"sequence": 1})
    write_json(path, {"sequence": 2})
    assert read_json(path) == {"sequence": 2}
    assert list(directory.iterdir()) == [path]


def test_exclusive_create_preserves_foreign_stage(tmp_path, monkeypatch):
    path = tmp_path / "worker.json"
    write_json(path, {"old": True})
    key = UUID(int=1)
    stage = tmp_path / ("worker.json.new-" + key.hex)
    stage.write_bytes(b"other writer")
    monkeypatch.setattr(metadata_io.uuid, "uuid4", lambda: key)
    with pytest.raises(FileExistsError):
        write_json(path, {"old": False})
    assert stage.read_bytes() == b"other writer"
    assert read_json(path) == {"old": True}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shared handles")
def test_read_snapshot_releases_before_decode(tmp_path, monkeypatch):
    path = tmp_path / "worker.json"
    path.write_bytes(b'\xef\xbb\xbf{"value": 1}')
    loads = json.loads

    def decode(raw):
        write_json(path, {"value": 2})
        return loads(raw)

    with monkeypatch.context() as patch:
        patch.setattr(metadata_io.json, "loads", decode)
        assert read_json(path) == {"value": 1}
    assert read_json(path) == {"value": 2}
    for data in (b"[]", b" " * (1024 * 1024) + b"{}"):
        path.write_bytes(data)
        with pytest.raises(ValueError):
            read_json(path)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows replacement semantics")
@pytest.mark.parametrize("name", ["operation.json", "artifact-write.json"])
def test_short_contention_reuses_one_stage(tmp_path, monkeypatch, name):
    path = tmp_path / name
    write_json(path, {"old": True})
    replace = os.replace
    attempts = []
    with path.open("rb") as reader:
        def observed(stage, dest):
            attempts.append(stage)
            try:
                replace(stage, dest)
            except PermissionError:
                assert read_json(path) == {"old": True}
                reader.close()
                raise

        monkeypatch.setattr(metadata_io.os, "replace", observed)
        metadata_io.publish_owned(path, {"token": tmp_path.name}, retry_replace=True)
    assert len(attempts) >= 2 and len(set(attempts)) == 1
    assert read_json(path) == {"token": tmp_path.name}
    assert not list(tmp_path.glob("*.new-*"))


@pytest.mark.parametrize("code,retry,expected", [(5, False, 1), (2, True, 1), (32, True, 2), (33, True, 2)])
@pytest.mark.skipif(sys.platform != "win32", reason="Windows error codes")
def test_only_owned_replacement_retries(tmp_path, monkeypatch, code, retry, expected):
    path = tmp_path / "operation.json"
    write_json(path, {"old": True})
    attempts = []
    original = os.replace

    def fail_once(stage, target):
        attempts.append(stage)
        if len(attempts) == 1:
            raise OSError(0, "fixture", str(stage), code)
        original(stage, target)

    monkeypatch.setattr(metadata_io.os, "replace", fail_once)
    if expected == 1:
        with pytest.raises(OSError) as error:
            metadata_io.publish_owned(path, {"token": tmp_path.name}, retry_replace=retry)
        assert error.value.winerror == code and read_json(path) == {"old": True}
    else:
        metadata_io.publish_owned(path, {"token": tmp_path.name}, retry_replace=retry)
    assert len(attempts) == expected
    assert not list(tmp_path.glob("*.new-*"))

@pytest.mark.skipif(sys.platform != "win32", reason="Windows error codes")
def test_replace_deadline_preserves_first_error_and_old_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "operation.json"
    write_json(path, {"old": True})
    attempts = []
    clock = [0.0]

    def busy(stage, target):
        error = OSError(0, "busy", str(stage), 32 if attempts else 5)
        attempts.append((clock[0], error))
        raise error

    def delay(seconds):
        clock[0] += seconds

    monkeypatch.setattr(metadata_io, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=delay))
    monkeypatch.setattr(metadata_io.os, "replace", busy)
    with pytest.raises(OSError) as error:
        metadata_io.publish_owned(path, {"token": tmp_path.name}, retry_replace=True)
    assert len(attempts) > 1 and error.value is attempts[0][1]
    assert attempts[-1][0] < 0.2 and clock[0] == pytest.approx(0.2)
    assert read_json(path) == {"old": True}
    assert not list(tmp_path.glob("*.new-*"))
