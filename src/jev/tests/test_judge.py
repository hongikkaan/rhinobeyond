"""Offline tests for OpenGateway Decisions core and standalone rb-judge MCP server."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import opengateway_decisions as decisions
from examples.make_samples import make_samples


@pytest.fixture
def sample():
    return json.loads((ROOT / "examples/scope.json").read_text(encoding="utf8"))


@pytest.fixture
def reply():
    return {
        "model": decisions.DECIDER,
        "answers": {
            "apply": {"type": "noul", "noul": 0.2},
            "scope": {"type": "choice", "choice": "reference", "confidence": 0.8,
                      "probabilities": {"edit": 0.05, "reference": 0.9, "unknown": 0.05}},
            "clarity": {"type": "score", "score": 1.5, "confidence": 0.6,
                        "legend": {"0": "불명확", "1": "추론 가능", "2": "명시됨"},
                        "probabilities": {"0": 0.1, "1": 0.3, "2": 0.6}},
        },
        "usage": {"input_tokens": 168, "output_tokens": 0, "total_tokens": 168},
    }


@pytest.mark.parametrize("state", ["검토", {"x": [None, True]}, [1, "two"]])
def test_wire(sample, reply, state):
    sample["state"] = state
    with patch.object(decisions, "_post", return_value=reply) as post:
        assert decisions.judge(sample) == reply
        assert json.loads(post.call_args.args[0]) == sample


@pytest.mark.parametrize("change", [
    {"state": None}, {"questions": {}}, {"model": "chat"}, {"send": True},
    {"images": ["one.png"]}, {"questions": {" ": {"type": "noul", "instructions": "?"}}},
    {"questions": {"a": {"type": "choice", "instructions": "?", "criteria": {"x": None}}}},
    {"questions": {"a": {"type": "score", "instructions": "?", "criteria": ["x"]}}},
    {"questions": {"a": {"type": "noul", "instructions": "?", "criteria": {"x": None}}}},
    {"model": decisions.JEV, "images": ["a"] * 9},
    {"model": decisions.JEV, "videos": [{"frames": ["f"] * 17}]},
    {"model": decisions.JEV, "videos": [{"frames": ["f"]}] * 2},
])
def test_invalid_inputs(sample, change):
    assert decisions.judge({**sample, **change})["error_code"] == "invalid_request"


def test_batch_limit(sample):
    q = sample["questions"]["apply"]
    sample["questions"] = {str(i): q for i in range(64)}
    mock_64 = {
        "model": decisions.DECIDER,
        "answers": {str(i): {"type": "noul", "noul": 0.5} for i in range(64)},
        "usage": {"input_tokens": 300, "output_tokens": 0, "total_tokens": 300},
    }
    with patch.object(decisions, "_post", return_value=mock_64):
        assert len(decisions.judge(sample)["answers"]) == 64
    sample["questions"]["65"] = q
    assert decisions.judge(sample)["error_code"] == "invalid_request"


def test_media(tmp_path, sample, reply):
    make_samples(tmp_path)
    req = {**sample, "model": decisions.JEV, "images": ["frame-0.png"] * 8,
           "videos": [{"frames": ["frame-1.png"] * 16}]}
    payload, size = decisions.prepare(decisions.Review.model_validate(req), tmp_path)
    assert size == 8 * (tmp_path / "frame-0.png").stat().st_size + 16 * (tmp_path / "frame-1.png").stat().st_size
    assert payload["images"][0].startswith("data:image/png;base64,")
    assert payload["videos"][0]["fps"] == 1
    assert "frame-0.png" not in json.dumps(payload)
    jev_reply = {**reply, "model": decisions.JEV}
    with patch.object(decisions, "_post", return_value=jev_reply):
        assert decisions.judge(req, media_root=tmp_path)["model"] == decisions.JEV
    assert decisions.judge(req)["error_code"] == "invalid_media"
    for name in ("../frame-0.png", str(tmp_path / "frame-0.png"), "compare.json", "missing.jpg"):
        req["images"] = [name]
        assert decisions.judge(req, media_root=tmp_path)["error_code"] == "invalid_media"


def test_byte_limits(tmp_path, sample, reply, monkeypatch):
    make_samples(tmp_path)
    file_size = (tmp_path / "frame-0.png").stat().st_size
    monkeypatch.setattr(decisions, "MIB", file_size // 18)
    req = {**sample, "model": decisions.JEV, "images": ["frame-0.png"]}
    with patch.object(decisions, "_post", return_value={**reply, "model": decisions.JEV}):
        assert decisions.judge(req, media_root=tmp_path)["model"] == decisions.JEV
    req["videos"] = [{"frames": ["frame-0.png"]}]
    assert decisions.judge(req, media_root=tmp_path)["error_code"] == "media_size"
    monkeypatch.setattr(decisions, "MIB", file_size // 21)
    req.pop("videos")
    assert decisions.judge(req, media_root=tmp_path)["error_code"] == "media_size"


@pytest.mark.parametrize("fault", ["missing", "type", "probability", "model", "usage", "label"])
def test_reject_bad_reply(sample, reply, fault):
    answers = reply["answers"]
    if fault == "missing":
        del answers["apply"]
    elif fault == "type":
        answers["scope"] = answers["apply"]
    elif fault == "probability":
        answers["apply"]["noul"] = 1.2
    elif fault == "model":
        reply["model"] = decisions.JEV
    elif fault == "usage":
        reply["usage"]["output_tokens"] = 2
    else:
        answers["clarity"]["legend"]["1"] = "unexpected"
    with patch.object(decisions, "_post", return_value=reply):
        assert decisions.judge(sample)["error_code"] == "invalid_response"


def test_no_redirect_or_error_body(sample, monkeypatch):
    with patch.object(decisions, "_token", return_value="fake-token") as auth, \
            patch.object(decisions.http.client, "HTTPSConnection") as https:
        monkeypatch.delenv("RHINOBEYOND_TEST_ROOT")
        response = https.return_value.getresponse.return_value
        response.status = 307
        response.read.return_value = b"private-body"
        result = decisions.judge(sample)
        assert result["error_code"] == "gateway_http"
        assert "fake-token" not in str(result) and "private-body" not in str(result)
        assert auth.call_count == https.return_value.request.call_count == 1
        assert https.call_args.kwargs["timeout"] == 45
        assert https.return_value.request.call_args.args[:2] == ("POST", "/v1/decisions")


def test_cli_stdin_and_offline_guard(tmp_path):
    env = dict(os.environ, RHINOBEYOND_TEST_ROOT=str(tmp_path))
    p_dup = subprocess.run(
        [sys.executable, "-E", "-s", "-B", "-X", "utf8", str(ROOT / "rb_judge.py"), "-"],
        input=b'{"a":1,"a":2}',
        capture_output=True,
        timeout=15,
        env=env,
    )
    assert p_dup.returncode == 1
    assert json.loads(p_dup.stdout)["error_code"] == "invalid_json"

    p_guard = subprocess.run(
        [sys.executable, "-E", "-s", "-B", "-X", "utf8", str(ROOT / "rb_judge.py"), "-"],
        input=(ROOT / "examples/scope.json").read_bytes(),
        capture_output=True,
        timeout=15,
        env=env,
    )
    assert p_guard.returncode == 1
    assert json.loads(p_guard.stdout)["error_code"] == "offline_test_guard"


def test_stdio_server_exposes_clean_schema_without_send(tmp_path, sample):
    async def check():
        env = dict(os.environ, RHINOBEYOND_TEST_ROOT=str(tmp_path))
        server = StdioTransport(
            command=sys.executable,
            args=["-E", "-s", "-B", "-X", "utf8", str(ROOT / "rb_judge.py"), "--stdio",
                  "--media-root", str(tmp_path)],
            env=env,
        )
        async with Client(server) as client:
            tools = await client.list_tools()
            assert [t.name for t in tools] == [
                "judge_01-review",
                "judge_02-inspect_pdf",
                "judge_03-audit_feedback",
                "judge_04-inspect_view",
                "judge_05-audit_claims",
            ]
            for t in tools:
                assert "__" not in t.name
                assert "send" not in (t.input_schema.get("properties") or {})
            guarded = await client.call_tool("judge_01-review", {"request": sample})
            assert guarded.structured_content["error_code"] == "offline_test_guard"
            Image.new("RGB", (100, 100), "white").save(tmp_path / "input.pdf")
            empty = await client.call_tool("judge_02-inspect_pdf", {
                "pdf_path": "input.pdf", "pages": [], "receipt_path": "receipt.json", "write_receipt": True,
            })
            assert empty.structured_content["error_code"] == "invalid_page"
            assert not (tmp_path / "receipt.json").exists()
            local_claims = await client.call_tool("judge_05-audit_claims", {"spec": {"layer_names": ["M::1F::벽"]}})
            assert local_claims.structured_content["mode"] == "local_only"

    asyncio.run(check())
