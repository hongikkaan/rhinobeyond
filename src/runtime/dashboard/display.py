"""Trusted display contract; the selected SQLite file cannot define it."""

from typing import Any


def item(key, label=None, format="text", **options):
    return {"key": key, "label": key if label is None else label, "format": format, **options}


def _detail(*keys):
    # Legacy JSON columns still need decoding; semantic values arrive typed.
    return [item(key, format="json" if key.endswith("_json") else "value") for key in keys]


# Layouts consume semantic values, except explicit stored-column opt-ins.
VIEWS: dict[str, dict[str, Any]] = {
    "files": {
        "description": "파일에서 장면과 작업으로 이어지는 프로젝트의 연결을 살펴봅니다.",
        "columns": [
            item("name", "파일명", "detail"),
            item("description", "설명", stored=True),
            item("scenes", "Scene", "refs", view="scenes"),
            item("holons", "Holon", "refs", view="holons"),
            item("phases", "Phase", "refs", view="phases"),
            item("plan_outline", "Plan", "outline", fallback="tasks", view="tasks"),
        ],
        "detail": _detail("file_name", "description", "registered", "created_at", "updated_at"),
    },
    "scenes": {
        "description": "장면에 연결된 Holon과 작업의 맥락을 읽습니다.",
        "columns": [
            item("name", "Scene 이름", "detail"),
            item("holons", "Holon", "refs", view="holons"),
            item("objects", "객체 이름", "joined"),
            item("tasks", "Plan", "refs", view="tasks"),
        ],
        "detail": _detail("scene_id", "name", "description", "file_name", "units", "revision", "created_at", "updated_at"),
    },
    "holons": {
        "description": "건축 요소의 의미와 저장된 장면·부모 관계를 살펴봅니다.",
        "columns": [
            item("name", "Holon 이름", "detail"),
            item("scenes", "Scene", "refs", view="scenes"),
            item("parent", "부모 Holon", "refs", view="holons"),
            item("object_count", "객체 수 · 저장 요약"),
            item("availability", "등록 상태"),
        ],
        "detail": _detail(
            "ontological_id", "component_id", "name", "meaning", "file_name", "parent_ontological_id",
            "parent_component_id", "availability", "object_count", "effective_object_count",
            "effective_summary_stale", "object_types_json", "bounds_json", "object_names_json",
            "scene_ids_json", "created_at", "updated_at",
        ),
    },
    "phases": {
        "description": "Phase별 작업과 진행 맥락을 함께 읽습니다.",
        "columns": [item("name", "Phase 이름", "detail"), item("tasks", "Plan", "refs", view="tasks")],
        "detail": _detail(
            "phase_id", "name", "description", "file_name", "status", "depends_on_json",
            "previous_id", "created_at", "updated_at",
        ),
    },
    "tasks": {
        "description": "관계가 있는 작업을 곁에 두고 Plan 버전별 현황·목표·판단·산출물을 읽습니다.",
        "renderer": "task",
        "identity": [
            item("phase", "", "name", empty="Phase 미지정", style="task-phase"),
            item("assigned_file_names", "배정 파일", "joined", empty="미지정", style="task-files"),
            item("context_file_names", "context", "joined", labels="file_relations", style="task-files"),
            item("legacy_phase_file_names", "legacy_phase", "joined", labels="file_relations", style="task-files"),
        ],
        "badges": [item("status", format="status")],
        "meta": [],
        "body": [
            item("grounding", "Grounding (현황)", format="value", owner="version"),
            item("goal", "Goal (설계 방향)", format="value", owner="version"),
            item("feedback", "Feedback", format="value", owner="version"),
            item("takeaways", "Takeaways", format="value", owner="version"),
            item("design_rationale", "Design Rationale", format="value", owner="version"),
            item("completed_summary", "완료한 내용", format="value", owner="plan"),
            item("input_refs", "Input Refs", format="value", owner="version", alias="input_refs_json", alias_format="json"),
            item("output_refs", "Output Refs", format="value", owner="version", alias="output_refs_json", alias_format="json"),
            item("artifact_refs", "Artifact Refs", format="value", owner="version", alias="artifact_refs_json", alias_format="json"),
            item("artifact_dir", "Artifact Dir", format="value", owner="version"),
        ],
    },
}

PLAN_STORAGE = {
    "plan": {
        "plan_id": "plan_id",
        "completed_summary": "completed_summary",
        "plan_artifact_dir": "artifact_dir",
        "created_at": "created_at",
        "updated_at": "updated_at",
    },
    "version": {
        "grounding": "grounding",
        "goal": "goal",
        "takeaways": "takeaways",
        "design_rationale": "design_rationale",
        "input_refs": "input_refs_json",
        "output_refs": "output_refs_json",
        "artifact_refs": "artifact_refs_json",
        "artifact_dir": "artifact_dir",
        "feedback": "feedback",
        "status": "status",
        "version_created_at": "created_at",
        "version_updated_at": "updated_at",
    },
}

FILTERS = {
    "file": {
        "label": "파일명", "short": "파일", "all": "전체 파일", "options": "files",
        "views": ("tasks", "phases", "scenes", "holons"),
    },
    "phase": {"label": "Phase", "all": "전체 Phase", "options": "phases", "views": ("tasks",)},
    "scene": {"label": "Scene", "all": "전체 Scene", "options": "scenes", "views": ("tasks", "holons")},
    "status": {
        "label": "Plan 상태", "short": "상태", "all": "전체 상태", "options": "statuses",
        "labels": "statuses", "views": ("tasks",),
    },
    "execution": {
        "label": "진행 이력", "all": "전체 진행 이력", "requires": "has_execution_history",
        "choices": {"unstarted": "아직 시작 안 함"}, "views": ("tasks",),
        "help": "버전 1의 대기 상태이고 저장된 작업 기록·산출물이 없는 Plan입니다.",
    },
}

LABELS = {
    "statuses": {
        "pending": "대기", "running": "진행 중", "completed": "완료",
        "failed": "실패", "blocked": "막힘", "paused": "일시정지",
    },
    "file_relations": {"assigned": "직접 배정", "context": "Scene·Holon 맥락", "legacy_phase": "이관 전 Phase 연결"},
    "plan_relations": {
        "previous": "직전 Plan", "next": "다음 Plan", "related": "관련 Plan",
        "parent": "부모 Plan", "child": "자식 Plan",
    },
    "history": {
        "partial": "일부 기록 · 이 버전에 남아 있는 자료만 표시합니다.",
        "snapshot": "과거 버전 · 저장된 버전 기록",
    },
    "copy": {
        "plan_detail": "Plan 상세",
        "plan_detail_button": "Plan 상세 ↗",
        "version_choice": "조회할 버전",
        "version_number": "Version {value}",
        "version_live": "현재",
        "version_missing": "버전 미기록",
        "partial": "일부 기록",
        "previous_version": "이전 버전",
        "next_version": "다음 버전",
        "current_identity": "현재 연결된 Phase · 파일",
        "current_scenes": "현재 연결된 Scene",
        "current_relations": "현재 연결된 Plan",
        "comparison": "연결된 Plan 비교",
        "comparison_choice": "연결된 Plan 나란히 읽기",
        "comparison_hint": "목록의 검색·필터와 독립적으로 연결된 작업을 읽습니다.",
        "ancestor": "상위 맥락",
        "shared_child": "연결된 하위 Plan",
        "unavailable_parent": "표시할 수 없는 상위 참조 있음",
        "task_context": "Plan context",
    },
}


STATUS_TONES = {"completed": "success", "running": "active", "blocked": "warning", "failed": "warning"}


def browser_display():
    # Never send source ownership or raw-column opt-ins as renderer instructions.
    views = {}
    for name, spec in VIEWS.items():
        views[name] = {
            slot: [{key: value for key, value in entry.items() if key not in {"stored", "owner"}} for entry in entries]
            for slot, entries in spec.items() if isinstance(entries, list)
        }
        views[name]["description"] = spec["description"]
        views[name]["renderer"] = spec.get("renderer", "table")
    return {"views": views, "filters": FILTERS, "labels": LABELS, "status_tones": STATUS_TONES}


def select_fields(record, keys):
    return {key: record[key] for key in keys if key in record}


def stored_columns(view, record):
    return select_fields(record, (entry["key"] for entry in VIEWS[view]["columns"] if entry.get("stored")))


def detail_fields(view, record):
    return select_fields(record, _field_keys(VIEWS[view]["detail"]))


def _field_keys(entries):
    for entry in entries:
        yield entry["key"]
        if "alias" in entry:
            yield entry["alias"]
