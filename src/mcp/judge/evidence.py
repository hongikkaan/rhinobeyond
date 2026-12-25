"""Derive review evidence from completed page reports and observed Plan rows."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def pdf_coverage(total_pages: int, page_reports: list[dict[str, Any]]) -> dict[str, Any]:
    completed = [report["page"] for report in page_reports if "model_answers" in report]
    return {
        "evaluated_pages": completed,
        "all_pages_evaluated": bool(completed) and set(completed) == set(range(1, total_pages + 1)),
        "live_model_evaluated": bool(completed),
    }


@dataclass(frozen=True)
class PlanObservation:
    record: dict[str, Any] | None
    # Only a DB lookup can establish that a requested row was missing.
    missing_version_no: int | None = None

    @classmethod
    def from_lookup(cls, record: dict[str, Any], requested: int | None) -> PlanObservation:
        if not record["found"] or "inspected_version_no" in record:
            return cls(record)
        return cls(record, record["active_version_no"] if requested is None else requested)

    @property
    def has_plan_questions(self) -> bool:
        return self.missing_version_no is None and bool(self.record and self.record.get("found", True))

    def missing_version_issue(self) -> dict[str, Any] | None:
        if self.missing_version_no is None:
            return None
        return {
            "code": "plan_version_not_found",
            "version_no": self.missing_version_no,
            "detail": f"Plan의 {self.missing_version_no}회차를 찾을 수 없어 해당 회차를 검수하지 못했습니다.",
        }
