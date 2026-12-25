"""Trusted display contract; the selected SQLite file cannot define it."""

from typing import Any


def item(key, label=None, format="text", **options):
    return {"key": key, "label": key if label is None else label, "format": format, **options}


def _detail(*keys):
    # Legacy JSON columns still need decoding; semantic values arrive typed.
    return [item(key, format="json" if key.endswith("_json") else "value") for key in keys]


# Layouts consume semantic values, except explicit stored-column opt-ins.
VIEWS: dict[str, dict[str, Any]] = {
    "files": {"description": "파일에서 장면과 작업으로 이어지는 프로젝트의 연결을 살펴봅니다.",
              "columns": [item("name", "파일명", "detail"), item("description", "설명", stored=True),
                          item("scenes", "Scene", "refs", view="scenes"), item("holons", "Holon", "refs", view="holons"),
                          item("phases", "Phase", "refs", view="phases"),
                          item("plan_outline", "Task", "outline", fallback="tasks", view="tasks")],
              "detail": _detail("file_name", "description", "registered", "created_at", "updated_at")},
    "scenes": {"description": "장면에 연결된 Holon과 작업의 맥락을 읽습니다.",
               "columns": [item("name", "Scene 이름", "detail"), item("holons", "Holon", "refs", view="holons"),
                           item("objects", "객체 이름", "joined"), item("tasks", "Task", "refs", view="tasks")],
               "detail": _detail("scene_id", "name", "description", "file_name", "units", "revision", "created_at", "updated_at")},
    "holons": {"description": "건축 요소의 의미와 저장된 장면·부모 관계를 살펴봅니다.",
               "columns": [item("name", "Holon 이름", "detail"), item("scenes", "Scene", "refs", view="scenes"),
                           item("parent", "부모 Holon", "refs", view="holons"),
                           item("object_count", "객체 수 · 저장 요약"), item("availability", "등록 상태")],
               "detail": _detail("ontological_id", "component_id", "name", "meaning", "file_name", "parent_ontological_id",
                          "parent_component_id", "availability", "object_count", "effective_object_count",
                          "effective_summary_stale", "object_types_json", "bounds_json", "object_names_json",
                          "scene_ids_json", "created_at", "updated_at")},
    "phases": {"description": "Phase별 작업과 진행 맥락을 함께 읽습니다.",
               "columns": [item("name", "Phase 이름", "detail"), item("tasks", "Task", "refs", view="tasks")],
               "detail": _detail("phase_id", "name", "description", "file_name", "status", "depends_on_json", "previous_id",
                          "created_at", "updated_at")},
    "tasks": {"description": "관계가 있는 작업을 곁에 두고 회차별 Step과 피드백을 읽습니다.", "renderer": "task",
              "identity": [item("phase", "", "name", empty="Phase 미지정", style="task-phase"),
                           item("assigned_file_names", "배정 파일", "joined", empty="미지정", style="task-files"),
                           item("context_file_names", "context", "joined", labels="file_relations", style="task-files"),
                           item("legacy_phase_file_names", "legacy_phase", "joined", labels="file_relations", style="task-files")],
              "badges": [item("status", format="status")],
              "meta": [item("revision", "REV", separator=" ", empty="미기록", style="task-revision")]},
    "steps": {"description": "Task별 현재 회차의 Step과 판단·입출력 기록을 찾아봅니다.", "renderer": "step",
              "summary": [item("step_type", "", empty="유형 미기록", style="step-type"),
                          item("name", "", style="step-name"), item("status", "", "status"),
                          item("task", "", "name", style="step-task")],
              "identity": [item("kind", style="step-kind", empty="미기록")],
              "meta": [item("loop_no", style="step-loop", empty="미기록"), item("id", "step_id", style="identity")],
              "body": [item("takeaways", format="value", owner="loop"),
                       item("design_rationale", format="value", owner="loop"),
                       item("input_refs", format="value", owner="loop", alias="input_refs_json", alias_format="json"),
                       item("output_refs", format="value", owner="loop", alias="output_refs_json", alias_format="json")],
              "detail": [*_detail("plan_id", "step_id", "name", "step_type", "kind", "position",
                                  "goal", "objective", "loop_no", "revision", "status", "component_ids", "ontological_ids"),
                         item("depends_on", format="value", alias="depends_on_json", alias_format="json")]},
}

PLAN_STORAGE = {
    "plan": {"plan_id": "plan_id", "goal": "goal", "scope": "scope", "artifact_dir": "artifact_dir",
             "artifact_refs": "artifact_refs_json", "created_at": "created_at", "updated_at": "updated_at"},
    "loop": {"feedback": "feedback", "loop_created_at": "created_at"},
}

FILTERS = {
    "file": {"label": "파일명", "short": "파일", "all": "전체 파일", "options": "files",
             "views": ("tasks", "steps", "phases", "scenes", "holons")},
    "phase": {"label": "Phase", "all": "전체 Phase", "options": "phases", "views": ("tasks", "steps")},
    "scene": {"label": "Scene", "all": "전체 Scene", "options": "scenes", "views": ("tasks", "steps", "holons")},
    "status": {"label": "Plan 상태", "short": "상태", "all": "전체 상태", "options": "statuses",
               "labels": "statuses", "views": ("tasks",)},
    "execution": {"label": "실행 이력", "all": "전체 실행 이력", "requires": "has_execution_history",
                  "choices": {"unstarted": "아직 시작 안 함"}, "views": ("tasks",),
                  "help": "실행한 Loop와 저장된 작업 기록이 없는 Plan입니다. 대기 상태와 겹칠 수 있습니다."},
}

LABELS = {
    "statuses": {"pending": "대기", "running": "진행 중", "completed": "완료", "failed": "실패",
                 "blocked": "막힘", "paused": "일시정지"},
    "file_relations": {"assigned": "직접 배정", "context": "Scene·Holon 맥락", "legacy_phase": "이관 전 Phase 연결"},
    "plan_relations": {"previous": "직전 Plan", "next": "다음 Plan", "related": "관련 Plan", "parent": "부모 Plan",
                       "child": "자식 Plan"},
    "history": {"partial": "일부 기록 · 이 회차에 남아 있는 자료만 표시합니다.",
                "snapshot": "과거 회차 · 마지막으로 저장된 revision"},
    "copy": {"plan_detail": "Plan 상세", "step_detail": "Step 전체 기록 ↗", "loop_choice": "조회할 회차",
             "loop_number": "Loop {value}", "loop_before": "실행 전 기록 (0)", "loop_live": "현재",
             "loop_unstarted": "실행 전", "loop_missing": "회차 미기록", "partial": "일부 기록",
             "previous_loop": "이전 회차", "next_loop": "다음 회차", "current_identity": "현재 연결된 Phase · 파일",
             "current_scenes": "현재 연결된 Scene", "current_relations": "현재 연결된 Task",
             "comparison": "연결된 Plan 비교", "comparison_choice": "연결된 Task 나란히 읽기",
             "comparison_hint": "목록의 검색·필터와 독립적으로 연결된 작업을 읽습니다.",
             "ancestor": "상위 맥락", "shared_child": "연결된 하위 Task",
             "unavailable_parent": "표시할 수 없는 상위 참조 있음", "task_context": "Task context"},
}


STATUS_TONES = {"completed": "success", "running": "active", "blocked": "warning", "failed": "warning"}


def browser_display():
    # Never send source ownership or raw-column opt-ins as renderer instructions.
    views = {}
    for name, spec in VIEWS.items():
        views[name] = {slot: [{key: value for key, value in entry.items() if key not in {"stored", "owner"}}
                             for entry in entries]
                       for slot, entries in spec.items() if isinstance(entries, list)}
        views[name]["description"] = spec["description"]
        views[name]["renderer"] = spec.get("renderer", "table")
    return {"views": views, "filters": FILTERS, "labels": LABELS, "status_tones": STATUS_TONES}


def select_fields(record, keys):
    return {key: record[key] for key in keys if key in record}


def stored_columns(view, record):
    return select_fields(record, (entry["key"] for entry in VIEWS[view]["columns"] if entry.get("stored")))


def step_loop_fields():
    yield "status"  # State used by both the workflow filter and Step badge.
    entries = (entry for entry in VIEWS["steps"]["body"] if entry.get("owner") == "loop")
    yield from _field_keys(entries)


def step_fields(record, *, slot):
    spec = VIEWS["steps"]
    slots = ("detail", "body") if slot == "detail" else ("summary", "identity", "meta", "body")
    return select_fields(record, (key for part in slots for key in _field_keys(spec[part])))


def detail_fields(view, record):
    return select_fields(record, _field_keys(VIEWS[view]["detail"]))


def _field_keys(entries):
    for entry in entries:
        yield entry["key"]
        if "alias" in entry:
            yield entry["alias"]
