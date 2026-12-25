# Phase·Plan·Version 도구 계약

계획 도구는 생성 `plan_02-create` tool, 작업 대상 선택 `plan_03-set_working` tool, 조회 `plan_05-get` tool, 목록 `plan_08-list` tool, 리비전 목록 `plan_07-list_revisions` tool, 폴더명 변경 `plan_09-rename_artifact_folder` tool, 수정 `plan_12-update` tool로 구성된다. Plan은 2계층(`Phase → Plan`)이며, 각 Plan은 버전(`version_no` = 1, 2, ...)과 버전 내 리비전(`(plan_id, version_no, revision)`)을 가진다.

기본 조회 순서는 `plan_08-list` tool의 `target="phase"` → 같은 도구의 `target="plan"`과 `phase_id` → `plan_05-get` tool이다. `plan_02-create`, `plan_05-get`, `plan_08-list`, `plan_12-update`는 `target`과 허용 필드를 최상위 인자로 받으며(하위 호환을 위해 경계에서 기존 `{"request": {...}}` 래퍼도 풀어 전달), 다른 대상의 필드와 알 수 없는 필드는 요청 전체를 거절한다. 도구별 입력·출력과 필드 제약은 [Plan 도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#plan)을 따른다.

이 모듈의 조회에는 `include_ids`가 없고 ID를 항상 출력한다. 작업 상태값은 `pending | running | paused | completed | failed | blocked`다. 통합 상세 응답의 최상위 `status`는 선택한 항목의 작업 상태다. 목록·생성·작업 선택 성공은 `status: executed`, 오류는 `status: error`와 `message`를 사용한다. 수정 응답의 적용 여부와 부분 성공은 아래 계약을 따른다.

## Plan Version 구조

각 Plan Version(`plan_versions`)은 다음 필드를 독립적으로 소유한다.

- `grounding`: 현재 대상 공간·장면·도면의 현황과 출발 기준 서술.
- `goal`: 이 Plan에서 무엇이 어디까지 성립하거나 확인되면 끝낼 수 있는지 합의한 설계 방향.
- `takeaways`: 다음 작업·버전에 넘길 핵심 결론과 확인 사항.
- `design_rationale`: 설계 결정의 이유와 근거.
- `input_refs`, `output_refs`: `<항목 유형>: <참조 내용>` 문자열 목록 (`file: ...`, `layout: ...`, `named view: ...`).
- `artifact_refs`: 산출물 파일 참조 목록.
- `artifact_dir`: 버전별 산출물 폴더 (`<plan_dir>/01`, `<plan_dir>/02`, ...). `plan_03-set_working` tool 실행 전에는 빈 문자열이다.
- `feedback`: 해당 버전에 대한 사용자 피드백.
- `status`, `revision`, `created_at`, `updated_at`.

Plan 생성(`plan_02-create` tool)은 `version_no=1`, `revision=1`, `status="pending"`을 초기화하며 초기 스냅샷(`create_plan`)을 `plan_revisions`에 기록한다.

## 통합 상세 조회와 목록

`plan_05-get` tool은 `target="phase"`일 때 `phase_id`, `target="plan"`일 때 `plan_id`와 선택적 `version_no`를 받는다.

- 공통 출력은 `type`, `name`, `status`, `phase_id` 또는 `plan_id`이며, Plan은 `version_no`, `read_only`, `file_name`을 반환한다.
- `include_details=true`일 때 `phase`는 `description`, `depends_on`, `previous_id`, `plan_titles`, `legacy_file_candidates`(있는 경우)를 포함하고, `plan`은 `grounding`, `goal`, `takeaways`, `design_rationale`, `completed_summary`, `input_refs`, `output_refs`, `artifact_refs`, `artifact_dir`, `plan_artifact_dir`, `feedback`, `phase`, `scene_ids`, `holon_ids`, `depends_on`, `previous_id`, `parent_plan`, `child_plan`, `created_at`, `updated_at`을 포함한다.
- 과거 버전(`version_no` < 현재 버전) 조회는 `read_only=true`다.

`plan_08-list` tool의 `target="version"`은 한 Plan의 모든 버전(`01`, `02`, ...)을 `version_no` 오름차순으로 반환한다. `plan_07-list_revisions` tool은 `(version_no, revision)` 내림차순으로 리비전 이력을 반환한다.

## 작업 대상 선택과 버전 전환 (`plan_03-set_working`)

- `plan_03-set_working` tool은 현재 연결에서 작업할 Plan을 선택하고 `work.json`에 `(plan_id, version_no, artifact_dir)`를 바인딩하며 `<plan_dir>/<NN>`(`01`, `02`, ...) 폴더를 생성한다.
- `mode="start"`(기본값)는 현재 버전을 바인딩하고 상태를 `running`으로 전환하며 필요 시 `grounding`·`feedback` 등을 갱신한다.
- `mode="next_version"`은 마감되는 현재 버전에 `takeaways`·`design_rationale`·`output_refs`·`feedback`을 기록한 뒤 다음 버전(`version_no + 1`)을 생성하고 이전 버전의 `grounding`과 `goal`을 이어받으며, `status="pending"`, `revision=1`, 빈 `feedback`·판단·참조 필드로 시작한다.
- `mode="complete"`는 미정리 Layout·Named View가 있거나 `completed_summary`가 비어 있으면 먼저 `status="cleanup_pending"`과 `cleanup_audit`을 반환하고, 정리·저장 후 `cleanup_confirmed=true`로 재호출하면 `status="completed"`로 완료한다.
- `cleanup_temp=true`이면 선택 저장 후 연결된 Rhino 문서의 `temp` 하위 레이어·객체를 정리한다. 최상위 `temp` 레이어는 유지하며, Worksession 참조·외부 파일은 보존한다.
- `plan_09-rename_artifact_folder` tool은 `version_no=1`인 Plan의 루트 폴더(`<plan_dir>`) 이름을 변경하고 버전 경로와 현재 참조를 함께 갱신한다. 새 버전(`version_no > 1`)이 생성된 뒤에는 이전 버전 경로 보존을 위해 이름을 변경할 수 없다.

## 수정 (`plan_12-update`)

- `plan_12-update` tool은 Phase 또는 Plan의 현재 버전을 수정한다.
- `depends_on`은 `add`/`remove` 패치로 동작하고, `input_refs`, `output_refs`, `artifact_refs`, `file_name`, `scene_ids`, `holon_ids`, `parent_plan`, `child_plan`은 배열 전체 교체다. 생략·`null`은 유지, `[]`는 비운다.
- 실제 저장 값이 변경될 때만 현재 버전의 `revision`이 1 증가하고 `plan_revisions`에 스냅샷을 저장한다. `target="plan"`에서 `status="completed"` 직접 변경은 `use_set_working_complete`로 차단하고 `plan_03-set_working` tool(`mode="complete"`)을 `next_step_guide`로 안내한다.

## Plan의 파일 연결

`plan_02-create` tool과 `plan_12-update` tool의 `target="plan"`에서 `file_name`은 `context_04-get_project_info` tool의 `project.files`에 등록된 파일명의 배열을 받는다. 입력 순서를 보존한다. 수정에서 생략·`null`은 현재 값을 유지하고 `[]`는 모든 연결을 해제한다.
