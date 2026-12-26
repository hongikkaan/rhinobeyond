"""OpenGateway Decisions only. No dependency on Hermes or the Rhino document runtime."""
from __future__ import annotations

import base64
import http.client
import io
import json
import math
import os
from pathlib import Path
import subprocess
from typing import Annotated, Literal, Self

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

DECIDER = "sionic-ai/decider-4b"
JEV = "sionic-ai/jev-omni"
MIB = 1024 * 1024
TOKEN_REL = Path("dotfiles/hermes/OpenGatewayToken.ps1")


class JudgeError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Question(Input):
    type: Literal["noul", "choice", "score"]
    instructions: str | dict[str, JsonValue] | list[JsonValue]
    criteria: dict[str, str | None] | list[str] | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        c = self.criteria
        if not self.instructions or isinstance(self.instructions, str) and not self.instructions.strip():
            raise ValueError("question instructions are required")
        if isinstance(c, dict) and any(not k.strip() for k in c):
            raise ValueError("empty option")
        if self.type == "noul" and c is not None:
            if not isinstance(c, dict) or set(c) - {"true", "false"}:
                raise ValueError("expected true/false criteria")
        if self.type == "choice" and (not isinstance(c, dict) or len(c) < 2):
            raise ValueError("at least two choices required")
        if self.type == "score" and (
            not isinstance(c, list) or not 2 <= len(c) <= 10 or not all(x.strip() for x in c)
        ):
            raise ValueError("expected 2–10 ordered criteria")
        return self


class Video(Input):
    frames: list[str] = Field(min_length=1, max_length=16)
    fps: float = Field(default=1.0, gt=0)


class Review(Input):
    model: Literal["sionic-ai/decider-4b", "sionic-ai/jev-omni"] = DECIDER
    state: str | dict[str, JsonValue] | list[JsonValue]
    questions: dict[str, Question] = Field(min_length=1, max_length=64)
    images: list[str] = Field(default_factory=list, max_length=8)
    videos: list[Video] = Field(default_factory=list, max_length=1)

    @model_validator(mode="after")
    def check(self) -> Self:
        if any(not k.strip() for k in self.questions):
            raise ValueError("blank question ID")
        if self.model == DECIDER and (self.images or self.videos):
            raise ValueError("decider-4b is text only")
        return self


def _media(root: Path | None, name: str, remaining: int) -> tuple[str, int]:
    if not root or not name or Path(name).anchor or ":" in name or ".." in Path(name).parts:
        raise JudgeError("invalid_media", "지정한 미디어 폴더 아래의 상대경로가 필요합니다.")
    try:
        base = root.resolve(strict=True)
        target = base / name
        for part in (target, *target.parents):
            if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
                raise ValueError("symlink traversal rejected")
            if part == base:
                break
        path = target.resolve(strict=True)
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError
        size = path.stat().st_size
        if not 0 < size <= min(20 * MIB, remaining):
            raise JudgeError("media_size", "미디어는 개당 20 MiB, 합계 32 MiB 이내여야 합니다.")
        with path.open("rb") as f:
            data = f.read(size + 1)
        if len(data) != size:
            raise ValueError
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as img:
            mime = Image.MIME[img.format]
            img.verify()
    except (OSError, KeyError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise JudgeError("invalid_media", "폴더와 PNG, JPEG, WebP 파일을 확인하세요.") from exc
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii"), size


def prepare(review: Review, root: Path | None) -> tuple[dict, int]:
    payload = review.model_dump(exclude={"images", "videos"}, exclude_none=True)
    size = 0

    def encode(names):
        nonlocal size
        urls = []
        for name in names:
            url, length = _media(root, name, 32 * MIB - size)
            size += length
            urls.append(url)
        return urls

    if review.images:
        payload["images"] = encode(review.images)
    if review.videos:
        video = review.videos[0]
        payload["videos"] = [{"frames": encode(video.frames), "fps": video.fps}]
    return payload, size


def _locate_token_helper() -> tuple[Path, dict[str, str] | None]:
    home = Path.home()
    direct = home / TOKEN_REL
    if direct.is_file():
        return direct, None
    candidates = [*home.parents, *Path(__file__).resolve().parents]
    seen: set[Path] = set()
    for base in candidates:
        if base in seen:
            continue
        seen.add(base)
        helper = base / TOKEN_REL
        if helper.is_file():
            env = dict(os.environ)
            env["USERPROFILE"] = str(base)
            env["HOME"] = str(base)
            local_app = base / "AppData/Local"
            if local_app.is_dir():
                env["LOCALAPPDATA"] = str(local_app)
            return helper, env
    return direct, None


def _token() -> str:
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    helper, child_env = _locate_token_helper()
    dpapi_override = None
    if child_env and "LOCALAPPDATA" in child_env:
        candidate_dpapi = Path(child_env["LOCALAPPDATA"]) / "hermes/credentials/opengateway.dpapi"
        if candidate_dpapi.is_file():
            dpapi_override = candidate_dpapi
    try:
        result = subprocess.run(
            [str(exe), "-NoProfile", "-NonInteractive", "-File", str(helper)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, check=False, timeout=12,
            env=child_env,
        )
        token = result.stdout.decode("ascii", errors="ignore").strip() if result.returncode == 0 else ""
        if not token and dpapi_override is not None:
            fallback_env = dict(child_env or os.environ)
            fallback_env["OG_DPAPI_PATH"] = str(dpapi_override)
            cmd = (
                "$ErrorActionPreference='Stop';"
                "Import-Module \"$PSHOME\\Modules\\Microsoft.PowerShell.Security\\Microsoft.PowerShell.Security.psd1\";"
                "$s=ConvertTo-SecureString -String ([IO.File]::ReadAllText($env:OG_DPAPI_PATH));"
                "try{[Console]::Out.Write([Net.NetworkCredential]::new('',$s).Password)}finally{if($s){$s.Dispose()}}"
            )
            res2 = subprocess.run(
                [str(exe), "-NoProfile", "-NonInteractive", "-Command", cmd],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=12,
                env=fallback_env,
            )
            token = res2.stdout.decode("ascii").strip()
        if token and token.isprintable() and not any(ch.isspace() for ch in token):
            return token
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    raise JudgeError("auth_failed", "현재 Windows 사용자의 토큰 헬퍼를 확인하세요.")


def _post(body: bytes) -> dict:
    if os.environ.get("RHINOBEYOND_TEST_ROOT") and os.environ.get("RHINOBEYOND_JUDGE_ALLOW_SEND") != "1":
        raise JudgeError("offline_test_guard", "오프라인 검사 환경에서는 외부 OpenGateway 전송이 차단됩니다.")
    token = _token()
    conn = http.client.HTTPSConnection("apis.opengateway.ai", timeout=45)
    try:
        conn.request("POST", "/v1/decisions", body, {
            "Content-Type": "application/json", "Authorization": "Bearer " + token,
        })
        response = conn.getresponse()
        if response.status != 200:
            raise JudgeError("gateway_http", f"OpenGateway HTTP {response.status}. 요청을 재전송하지 않았습니다.")
        return json.loads(response.read(4 * MIB + 1))
    except (OSError, http.client.HTTPException) as exc:
        raise JudgeError("transport_error", "통신 실패. 요청 처리 여부가 미확정입니다.") from exc
    except (ValueError, RecursionError) as exc:
        raise JudgeError("invalid_response", "JSON 응답을 읽지 못했습니다.") from exc
    finally:
        conn.close()


Probability = Annotated[float, Field(ge=0, le=1)]


class Noul(BaseModel):
    type: Literal["noul"]
    noul: Probability


class Choice(BaseModel):
    type: Literal["choice"]
    choice: str
    probabilities: dict[str, Probability]
    confidence: Probability


class Score(BaseModel):
    type: Literal["score"]
    score: float = Field(ge=0)
    legend: dict[str, str]
    probabilities: dict[str, Probability]
    confidence: Probability


class Usage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: Literal[0]
    total_tokens: int = Field(ge=0)


class Reply(BaseModel):
    model: str
    answers: dict[str, Annotated[Noul | Choice | Score, Field(discriminator="type")]]
    usage: Usage


def _checked(review: Review, raw: dict) -> dict:
    reply = Reply.model_validate(raw, strict=True)
    if reply.model != review.model or reply.answers.keys() != review.questions.keys():
        raise ValueError
    if reply.usage.input_tokens != reply.usage.total_tokens:
        raise ValueError
    for key, ans in reply.answers.items():
        q = review.questions[key]
        if ans.type != q.type:
            raise ValueError
        if isinstance(ans, Noul):
            continue
        p = ans.probabilities
        if not math.isclose(sum(p.values()), 1, abs_tol=0.01):
            raise ValueError
        if isinstance(ans, Choice):
            if set(p) != set(q.criteria) or p.get(ans.choice) != max(p.values()):
                raise ValueError
        else:
            levels = {str(i): label for i, label in enumerate(q.criteria)}
            if ans.legend != levels or p.keys() != levels.keys() or ans.score > len(levels) - 1:
                raise ValueError
    return reply.model_dump()


def judge(request: dict, *, media_root: Path | None = None) -> dict:
    """Validate locally, then evaluate against OpenGateway /v1/decisions."""
    try:
        review = Review.model_validate(request)
        payload, _ = prepare(review, media_root)
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        raw = _post(body)
        try:
            return _checked(review, raw)
        except (ValueError, KeyError, TypeError):
            raise JudgeError("invalid_response", "모델, 질문별 답변 또는 사용량을 확인할 수 없습니다.") from None
    except JudgeError as exc:
        return {"error_code": exc.code, "message": str(exc)}
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False, include_context=False)[0]
        return {"error_code": "invalid_request", "message": f"입력 형식 오류 ({first['type']})",
                "field": list(first["loc"])}
    except (ValueError, RecursionError):
        return {"error_code": "invalid_request", "message": "유효한 JSON 입력이 필요합니다."}
