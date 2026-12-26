"""Public RhinoBeyond MCP registration for OpenGateway pre-inspection tools."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from pydantic import StrictBool, StrictFloat, StrictInt

from rhinobeyond.capture.capture_artifacts import capture_directory
from rhinobeyond.judge.inspectors import audit_claims, audit_feedback, inspect_pdf, inspect_view
from rhinobeyond.judge.local_metrics import file_sha256
from rhinobeyond.judge.opengateway_decisions import judge
from rhinobeyond.managed_paths import project_path, relative_path
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload

_VERBATIM_KEYS = frozenset({"plan_record", "model_answers", "answers"})


def _base_root() -> Path:
    return Path(os.environ.get("RHINOBEYOND_PROJECT_ROOT") or os.getcwd()).resolve()


def _relativize(value: Any, root: Path) -> Any:
    if isinstance(value, list):
        return [_relativize(item, root) for item in value]
    if isinstance(value, dict):
        return {
            key: (item if key in _VERBATIM_KEYS else _relativize(item, root))
            for key, item in value.items()
        }
    if isinstance(value, str) and "\n" not in value and os.path.isabs(value):
        return relative_path(value, str(root))
    return value


def _managed_rel(path_value: str | None, root: Path) -> Path | None:
    if path_value is None:
        return None
    if not isinstance(path_value, str) or not path_value.strip():
        raise ValueError("파일 경로는 비어 있지 않은 프로젝트 상대경로여야 합니다.")
    return project_path(path_value.strip(), base=root)


def _stage_dir(root: Path, subdir: str) -> Path:
    if os.environ.get("RHINOBEYOND_PROJECT_ROOT"):
        base_cap, _ = capture_directory("temp")
    else:
        base_cap = project_path(".rhinobeyond/tmp/captures", base=root)
    target = base_cap / f"judge_{subdir}"
    target.mkdir(parents=True, exist_ok=True)
    return target


def _normalize_result(result: dict, root: Path) -> dict:
    if "error_code" in result:
        err = error_payload(str(result.get("message") or "검수 요청 처리에 실패했습니다."), error_code=str(result["error_code"]))
        if "field" in result:
            err["field"] = result["field"]
        return err
    return _relativize(result, root)


def _discover_scene_db(root: Path, context: Any) -> Path | None:
    local_db = root / ".rhinobeyond/scene.sqlite3"
    if local_db.is_file() and not local_db.is_symlink():
        return local_db.resolve()
    store = getattr(context, "retrieval_store", None)
    db_obj = getattr(store, "_db", None)
    for attr in ("db_path", "_db_path", "path"):
        cand = getattr(db_obj, attr, None) or getattr(store, attr, None)
        if cand:
            p = Path(cand)
            if p.is_file():
                return p.resolve()
    env_db = os.environ.get("RHINO_MCP_STATE_DB")
    if env_db:
        p = Path(env_db)
        if p.is_file():
            return p.resolve()
    return None


def register(mcp, context):
    @public_tool(
        mcp,
        "judge_01-review",
        annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
        errors=True,
    )
    def judge_review(
        request: dict[str, Any],
    ) -> dict:
        root = _base_root()
        res = judge(request, media_root=root)
        return _normalize_result(res, root)

    @public_tool(
        mcp,
        "judge_02-inspect_pdf",
        annotations={"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
        errors=True,
    )
    def judge_inspect_pdf(
        pdf_path: str,
        previous_pdf_path: str | None = None,
        pages: list[StrictInt] | None = None,
        inspected_pages: list[StrictInt] | None = None,
        receipt_path: str | None = None,
        write_receipt: StrictBool = False,
        include_benchmark: StrictBool = False,
    ) -> dict:
        root = _base_root()
        try:
            curr = _managed_rel(pdf_path, root)
            prev = _managed_rel(previous_pdf_path, root)
            rcp = _managed_rel(receipt_path, root)
            if curr is None or not curr.is_file():
                return error_payload(f"PDF 파일을 찾을 수 없습니다: {pdf_path}", error_code="file_not_found")
            if prev is not None and not prev.is_file():
                return error_payload(f"이전 PDF 파일을 찾을 수 없습니다: {previous_pdf_path}", error_code="file_not_found")
            stage = _stage_dir(root, f"pdf_{file_sha256(curr)[:10]}")
        except (OSError, ValueError) as exc:
            return error_payload(str(exc), error_code="invalid_arguments")

        res = inspect_pdf(
            curr,
            allowed_root=root,
            previous_pdf_path=prev,
            pages=pages,
            inspected_pages=inspected_pages,
            receipt_path=rcp,
            write_receipt=write_receipt,
            include_benchmark=include_benchmark,
            work_dir=stage,
        )
        return _normalize_result(res, root)

    @public_tool(
        mcp,
        "judge_03-audit_feedback",
        annotations={"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
        errors=True,
    )
    def judge_audit_feedback(
        feedback_path: str,
        base_path: str | None = None,
        after_path: str | None = None,
        feedback_page: StrictInt = 1,
        base_page: StrictInt = 1,
        after_page: StrictInt = 1,
        custom_boxes: list[list[StrictFloat | StrictInt]] | None = None,
    ) -> dict:
        root = _base_root()
        try:
            fb = _managed_rel(feedback_path, root)
            bs = _managed_rel(base_path, root)
            af = _managed_rel(after_path, root)
            if fb is None or not fb.is_file():
                return error_payload(f"피드백 파일을 찾을 수 없습니다: {feedback_path}", error_code="file_not_found")
            if bs is not None and not bs.is_file():
                return error_payload(f"원본 파일을 찾을 수 없습니다: {base_path}", error_code="file_not_found")
            if af is not None and not af.is_file():
                return error_payload(f"수정 후 파일을 찾을 수 없습니다: {after_path}", error_code="file_not_found")
            if custom_boxes is not None:
                for b in custom_boxes:
                    if len(b) != 4 or any(not (0.0 <= float(v) <= 1.0) for v in b) or float(b[2]) <= float(b[0]) or float(b[3]) <= float(b[1]):
                        raise ValueError("custom_boxes 각 항목은 0.0~1.0 범위의 [x0, y0, x1, y1] (x0 < x1, y0 < y1)이어야 합니다.")
            stage = _stage_dir(root, f"feedback_{file_sha256(fb)[:10]}")
        except (OSError, ValueError) as exc:
            return error_payload(str(exc), error_code="invalid_arguments")

        res = audit_feedback(
            fb,
            allowed_root=root,
            base_path=bs,
            after_path=af,
            feedback_page=feedback_page,
            base_page=base_page,
            after_page=after_page,
            custom_boxes=custom_boxes,
            work_dir=stage,
        )
        return _normalize_result(res, root)

    @public_tool(
        mcp,
        "judge_04-inspect_view",
        annotations={"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
        errors=True,
    )
    def judge_inspect_view(
        image_path: str,
        mode: Literal["badge_pinpoint", "plan_zones"] = "plan_zones",
        page: StrictInt = 1,
        labels_legend: list[dict[str, Any]] | None = None,
        phenomenon: str = "부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림",
        include_benchmark: StrictBool = False,
    ) -> dict:
        root = _base_root()
        try:
            src = _managed_rel(image_path, root)
            if src is None or not src.is_file():
                return error_payload(f"이미지 또는 PDF 파일을 찾을 수 없습니다: {image_path}", error_code="file_not_found")
            stage = _stage_dir(root, f"view_{mode}_{file_sha256(src)[:10]}")
        except (OSError, ValueError) as exc:
            return error_payload(str(exc), error_code="invalid_arguments")

        res = inspect_view(
            src,
            allowed_root=root,
            mode=mode,
            page=page,
            labels_legend=labels_legend,
            phenomenon=phenomenon,
            include_benchmark=include_benchmark,
            work_dir=stage,
        )
        return _normalize_result(res, root)

    @public_tool(
        mcp,
        "judge_05-audit_claims",
        annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
        errors=True,
    )
    def judge_audit_claims(
        plan_id: str | None = None,
        version_no: StrictInt | None = None,
        pdf_path: str | None = None,
        inspected_pages: list[StrictInt] | None = None,
        receipt_path: str | None = None,
        intersect_summary: dict[str, Any] | None = None,
        layer_names: list[str] | None = None,
        plotbox_check: dict[str, StrictFloat | StrictInt] | None = None,
        instructions_context: str = "",
        candidate_items: dict[str, str] | None = None,
        agent_report: str = "",
    ) -> dict:
        root = _base_root()
        try:
            pdf_file = _managed_rel(pdf_path, root)
            rcp_file = _managed_rel(receipt_path, root)
            if pdf_file is not None and not pdf_file.is_file():
                return error_payload(f"PDF 파일을 찾을 수 없습니다: {pdf_path}", error_code="file_not_found")
        except (OSError, ValueError) as exc:
            return error_payload(str(exc), error_code="invalid_arguments")

        db_path = _discover_scene_db(root, context) if plan_id else None
        if plan_id and db_path is None:
            return error_payload("현재 프로젝트의 .rhinobeyond/scene.sqlite3를 찾을 수 없습니다.", error_code="db_not_found")

        spec: dict[str, Any] = {
            "project_root": str(root),
            "plan_id": plan_id,
            "version_no": version_no,
            "pdf_path": str(pdf_file) if pdf_file else None,
            "inspected_pages": inspected_pages,
            "receipt_path": str(rcp_file) if rcp_file else None,
            "intersect_summary": intersect_summary,
            "layer_names": layer_names,
            "plotbox_check": plotbox_check,
            "instructions_context": instructions_context,
            "candidate_items": candidate_items,
            "agent_report": agent_report,
        }
        if db_path is not None:
            spec["scene_db_path"] = str(db_path)

        res = audit_claims(spec, allowed_root=None)
        return _normalize_result(res, root)
