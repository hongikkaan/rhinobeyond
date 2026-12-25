"""Standalone JSON CLI and stdio MCP server for RhinoBeyond pre-inspection."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Literal

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from inspectors import audit_claims, audit_feedback, inspect_pdf, inspect_view
from opengateway_decisions import judge


def serve(root: Path | None):
    from fastmcp import FastMCP

    server = FastMCP("rb-judge")

    @server.tool(name="judge_01-review")
    def review(request: dict) -> dict:
        """Low-level OpenGateway Decisions evaluation.
        request contains model (sionic-ai/decider-4b or sionic-ai/jev-omni),
        state, questions (1..64), and optional relative images/videos under media-root.
        """
        return judge(request, media_root=root)

    @server.tool(name="judge_02-inspect_pdf")
    def tool_inspect_pdf(
        pdf_path: str,
        previous_pdf_path: str | None = None,
        pages: list[int] | None = None,
        inspected_pages: list[int] | None = None,
        receipt_path: str | None = None,
        write_receipt: bool = False,
        include_benchmark: bool = False,
    ) -> dict:
        """Inspect a submission PDF for layout/margin metrics, 300dpi scale & annotation crops,
        SHA-256 re-export tracking, and page-shift-aware Before/After visual regressions.
        """
        return inspect_pdf(
            pdf_path,
            allowed_root=root,
            previous_pdf_path=previous_pdf_path,
            pages=pages,
            inspected_pages=inspected_pages,
            receipt_path=receipt_path,
            write_receipt=write_receipt,
            include_benchmark=include_benchmark,
        )

    @server.tool(name="judge_03-audit_feedback")
    def tool_audit_feedback(
        feedback_path: str,
        base_path: str | None = None,
        after_path: str | None = None,
        feedback_page: int = 1,
        base_page: int = 1,
        after_page: int = 1,
        custom_boxes: list[list[float]] | None = None,
    ) -> dict:
        """Extract colored/diff markup regions from Feedback image/PDF, triage symbol type and
        handwriting legibility, and compare against revised After drawing when supplied.
        """
        return audit_feedback(
            feedback_path,
            allowed_root=root,
            base_path=base_path,
            after_path=after_path,
            feedback_page=feedback_page,
            base_page=base_page,
            after_page=after_page,
            custom_boxes=custom_boxes,
        )

    @server.tool(name="judge_04-inspect_view")
    def tool_inspect_view(
        image_path: str,
        mode: Literal["badge_pinpoint", "plan_zones"] = "plan_zones",
        page: int = 1,
        labels_legend: list[dict[str, Any]] | None = None,
        phenomenon: str = "부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림",
        include_benchmark: bool = False,
    ) -> dict:
        """Pinpoint Rhino object GUIDs from a labels=true viewport capture (mode='badge_pinpoint')
        or critique localized floor-plan quadrants/core organization (mode='plan_zones').
        """
        return inspect_view(
            image_path,
            allowed_root=root,
            mode=mode,
            page=page,
            labels_legend=labels_legend,
            phenomenon=phenomenon,
            include_benchmark=include_benchmark,
        )

    @server.tool(name="judge_05-audit_claims")
    def tool_audit_claims(spec: dict[str, Any]) -> dict:
        """Verify deterministic RhinoBeyond facts (PDF SHA-256, uninspected pages, unassessed intersections,
        layer naming, plotbox overflow, read-only Plan DB refs) and run Decider-4B scope & claim audit.
        """
        return audit_claims(spec, allowed_root=root)

    server.run(transport="stdio", show_banner=False)


def read_json(stream):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    return json.load(stream, object_pairs_hook=unique)


def _parse_int_list(raw: str | None) -> list[int] | None:
    if raw is None:
        return None
    return [int(part.strip()) for part in raw.split(",") if part.strip()]


def _emit(result: dict) -> int:
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 1 if "error_code" in result else 0


def _run_subcommand(argv: list[str]) -> int:
    cmd = argv[0]
    sub = argparse.ArgumentParser(prog=f"rb-judge {cmd}")
    sub.add_argument("--allowed-root", type=Path, default=None)
    sub.add_argument("--work-dir", type=Path, default=None)

    if cmd == "pdf":
        sub.add_argument("pdf_path")
        sub.add_argument("--previous", default=None)
        sub.add_argument("--pages", nargs="?", const="", default=None, help="comma-separated 1-based pages, e.g. 1,5")
        sub.add_argument("--inspected-pages", default=None, help="comma-separated pages claimed inspected")
        sub.add_argument("--receipt", default=None)
        sub.add_argument("--write-receipt", action="store_true")
        sub.add_argument("--benchmark", action="store_true")
        ns = sub.parse_args(argv[1:])
        return _emit(
            inspect_pdf(
                ns.pdf_path,
                allowed_root=ns.allowed_root,
                previous_pdf_path=ns.previous,
                pages=_parse_int_list(ns.pages),
                inspected_pages=_parse_int_list(ns.inspected_pages or None),
                receipt_path=ns.receipt,
                write_receipt=ns.write_receipt,
                include_benchmark=ns.benchmark,
                work_dir=ns.work_dir,
            )
        )

    if cmd == "feedback":
        sub.add_argument("feedback_path")
        sub.add_argument("--base", default=None)
        sub.add_argument("--after", default=None)
        sub.add_argument("--feedback-page", type=int, default=1)
        sub.add_argument("--base-page", type=int, default=1)
        sub.add_argument("--after-page", type=int, default=1)
        ns = sub.parse_args(argv[1:])
        return _emit(
            audit_feedback(
                ns.feedback_path,
                allowed_root=ns.allowed_root,
                base_path=ns.base,
                after_path=ns.after,
                feedback_page=ns.feedback_page,
                base_page=ns.base_page,
                after_page=ns.after_page,
                work_dir=ns.work_dir,
            )
        )

    if cmd == "view":
        sub.add_argument("image_path")
        sub.add_argument("--mode", choices=("badge_pinpoint", "plan_zones"), default="plan_zones")
        sub.add_argument("--page", type=int, default=1)
        sub.add_argument("--legend", type=Path, default=None, help="JSON file containing labels_legend list")
        sub.add_argument("--phenomenon", default="부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림")
        sub.add_argument("--benchmark", action="store_true")
        ns = sub.parse_args(argv[1:])
        legend_data = None
        if ns.legend is not None:
            raw_leg = json.loads(ns.legend.read_text(encoding="utf-8"))
            legend_data = raw_leg["labels_legend"] if isinstance(raw_leg, dict) and "labels_legend" in raw_leg else raw_leg
        return _emit(
            inspect_view(
                ns.image_path,
                allowed_root=ns.allowed_root,
                mode=ns.mode,
                page=ns.page,
                labels_legend=legend_data,
                phenomenon=ns.phenomenon,
                include_benchmark=ns.benchmark,
                work_dir=ns.work_dir,
            )
        )

    if cmd == "claims":
        sub.add_argument("spec_json", help="JSON file or - for stdin")
        ns = sub.parse_args(argv[1:])
        try:
            if ns.spec_json == "-":
                spec = read_json(sys.stdin.buffer)
            else:
                with Path(ns.spec_json).open("rb") as f:
                    spec = read_json(f)
        except (OSError, ValueError, RecursionError):
            return _emit({"error_code": "invalid_json", "message": "JSON 파일과 중복 키를 확인하세요."})
        return _emit(audit_claims(spec, allowed_root=ns.allowed_root))

    raise ValueError(f"Unknown subcommand: {cmd}")


def main(argv: list[str] | None = None) -> int:
    raw_args = sys.argv[1:] if argv is None else argv
    if raw_args and raw_args[0] in {"pdf", "feedback", "view", "claims"}:
        return _run_subcommand(raw_args)

    parser = argparse.ArgumentParser(description="OpenGateway Decisions pre-inspection CLI & MCP server")
    parser.add_argument("request", nargs="?", help="JSON file, - for stdin, or subcommand (pdf|feedback|view|claims)")
    parser.add_argument("--media-root", type=Path, help="allowed directory for MCP / media resolution")
    parser.add_argument("--stdio", action="store_true", help="serve MCP tools on stdin/stdout")
    args = parser.parse_args(raw_args)
    if args.stdio:
        if args.request:
            parser.error("--stdio does not accept a request file")
        serve(args.media_root)
        return 0
    if not args.request:
        parser.error("specify a request JSON file, -, --stdio, or subcommand (pdf|feedback|view|claims)")
    try:
        if args.request == "-":
            req = read_json(sys.stdin.buffer)
        else:
            path = Path(args.request)
            with path.open("rb") as f:
                req = read_json(f)
            if args.media_root is None:
                args.media_root = path.parent
        result = judge(req, media_root=args.media_root)
    except (OSError, ValueError, RecursionError):
        result = {"error_code": "invalid_json", "message": "JSON 파일과 중복 키를 확인하세요."}
    return _emit(result)


if __name__ == "__main__":
    sys.exit(main())
