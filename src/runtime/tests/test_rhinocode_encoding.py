import hashlib
import json
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import pytest

import rhinocode


def test_decode_text_handles_cp949_0xbf_and_bom():
    cp949_bytes = "오류 완료".encode("cp949")
    assert b"\xbf" in cp949_bytes
    assert rhinocode._decode_text(cp949_bytes) == "오류 완료"

    bom_bytes = "정상 완료".encode("utf-8-sig")
    assert rhinocode._decode_text(bom_bytes) == "정상 완료"

    invalid_bytes = b"\xff\x81\x8d"
    decoded = rhinocode._decode_text(invalid_bytes)
    assert "\ufffd" in decoded


def test_discover_instances_decodes_cp949_stdout_and_stderr(monkeypatch, tmp_path):
    fake_exe = tmp_path / "rhinocode.exe"
    fake_exe.write_bytes(b"")
    monkeypatch.setattr(rhinocode, "find_binary", lambda _explicit=None: fake_exe)

    payload = json.dumps([{"processId": 123, "pipeId": "pipe-1", "activeDoc": {"location": r"C:\모델\완성.3dm"}}], ensure_ascii=False)
    cp949_stdout = payload.encode("cp949")
    assert b"\xbf" in cp949_stdout

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=cp949_stdout, stderr=b""),
    )
    instances = rhinocode.discover_instances()
    assert instances[0]["activeDoc"]["location"] == r"C:\모델\완성.3dm"

    cp949_stderr = "RhinoCode 오류: 파이프 연결 실패".encode("cp949")
    assert b"\xbf" in cp949_stderr
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=cp949_stderr),
    )
    with pytest.raises(RuntimeError, match="오류"):
        rhinocode.discover_instances()


def test_get_execution_decodes_cp949_result_json(tmp_path):
    session_dir = tmp_path / "session"
    call_root = tmp_path / "calls"
    op_id = uuid4().hex
    req_id = uuid4().hex
    token = uuid4().hex
    exec_dir = call_root / op_id / ("rc-" + req_id[:12])
    exec_dir.mkdir(parents=True)

    result_bytes = json.dumps({"note": "오류 없이 완료"}, ensure_ascii=False).encode("cp949")
    assert b"\xbf" in result_bytes
    (exec_dir / "result.json").write_bytes(result_bytes)

    journal = {
        "schema": "rhinobeyond-rhinocode-execution",
        "version": 1,
        "layout": "compact-v1",
        "token": token,
        "operation_id": op_id,
        "request_id": req_id,
        "nonce": uuid4().hex,
        "source_hash": "a" * 64,
        "language": "python",
        "target": {
            "pid": 1,
            "process_start_ticks": "1",
            "document_serial": 1,
            "model_path": str(tmp_path / "Model.3dm"),
            "pipe_id": "pipe-1",
        },
        "child": None,
        "launch_protocol": "owned-v1",
    }
    (exec_dir / "request.json").write_text(json.dumps(journal), encoding="utf-8")
    completion = {
        "schema": "rhinobeyond-rhinocode-completion",
        "version": 1,
        "layout": "compact-v1",
        "status": "success",
        "token": token,
        "operation_id": op_id,
        "request_id": req_id,
        "nonce": journal["nonce"],
        "source_hash": journal["source_hash"],
        "target": journal["target"],
        "execution_complete": True,
        "mutation_state": "completed",
        "result_available": True,
        "result_bytes": len(result_bytes),
        "result_sha256": hashlib.sha256(result_bytes).hexdigest(),
    }
    (exec_dir / "complete.json").write_text(json.dumps(completion), encoding="utf-8")

    binding = {
        "token": token,
        "pid": 1,
        "process_start_ticks": "1",
        "document_serial": 1,
        "model_path": str(tmp_path / "Model.3dm"),
    }
    locations = {"session_dir": str(session_dir), "call_root": str(call_root)}
    runtime = rhinocode.RhinocodeExecution(binding, locations)
    runtime.handles[req_id] = SimpleNamespace(
        snapshot=lambda: {
            "request_id": req_id,
            "completed": True,
            "status": "executed",
            "completion": {**completion, "status": "executed"},
        }
    )
    execution = runtime.get_execution(request_id=req_id, include_result=True)
    assert execution["result"] == {"note": "오류 없이 완료"}
    assert "result_display_error" not in execution
