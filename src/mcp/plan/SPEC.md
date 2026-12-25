# Phase·Plan·Step 도구 계약

계획 도구는 생성 `plan_02-create` tool, 조회 `plan_05-get` tool, 목록 `plan_08-list` tool, 수정 `plan_12-update` tool 네 가지다. 각 호출은 단일 `request` 객체를 받고 `request.target`으로 대상을 선택한다. create는 `phase | plan`, get/list/update는 `phase | plan | step`을 지원한다. Step은 Plan 생성 시 scope 템플릿에서 자동 생성하며 독립 생성·추가·삭제 도구는 없다.

기본 조회 순서는 `plan_08-list` tool의 `request.target="phase"` → 같은 도구의 `request.target="plan"`과 `phase_id` → `plan_05-get` tool이다. 각 target에 허용된 필드만 입력할 수 있으며 다른 대상의 필드와 알 수 없는 필드는 요청 전체를 거절한다. 도구별 입력·출력과 필드 제약은 [Plan 도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#plan)을 따른다.

```json
{"request":{"target":"step","plan_id":"plan_example","step_id":"step_example","include_details":true}}
```

이 모듈의 조회에는 `include_ids`가 없고 ID를 항상 출력한다. 작업 상태값은 `pending | running | paused | completed | failed | blocked`다. 통합 상세 응답의 최상위 `status`는 선택한 항목의 작업 상태다. 목록·생성 성공은 `status: executed`, 오류는 `status: error`와 message를 사용한다. 수정 응답의 적용 여부와 부분 성공은 아래 계약을 따른다.

## 통합 상세 조회

`plan_05-get` tool은 `request.target="phase"`일 때 `phase_id`, `"plan"`일 때 `plan_id`, `"step"`일 때 `plan_id`와 `step_id`를 받는다. Phase 조회는 loop_no/revision을 받지 않는다.

공통 출력은 `type`, `name`, `status`와 대상별 `phase_id`, `plan_id` 또는 `step_id`다. Step은 소속 `plan_id`도 반환한다. Plan·Step에는 `loop_no`, `revision`, `read_only`가 포함된다. Plan은 기록된 `file_name` 배열을 최상위에 반환한다. `status`는 업무 상태이며 조회 오류는 `error`다.

`include_details=true`일 때 추가하는 본문은 다음과 같다.

- `phase`: description, depends_on, previous_id, plan_titles, legacy_file_candidates(기존 후보가 있는 경우).
- `plan`: goal, scope, phase, scene_ids, holon_ids, depends_on, previous_id, parent_plan, child_plan, artifact_dir, loop_artifact_dir, artifact_refs, feedback, created_at, updated_at, steps.
- `step`: step_type, input_refs, output_refs, takeaways, design_rationale.

Plan의 steps는 Step ID·역할·이름·상태의 요약이다. 특정 Step 조회는 해당 Step의 긴 입출력 기록을 읽는다. Plan의 시각은 KST `YYYY-MM-DD-HH:mm`으로 반환한다.

과거 기록은 `read_only=true`다. 과거 요약의 상세를 보려면 같은 target·ID·loop_no·revision을 유지하고 include_details=true로 조회한다. 현재 기록이 필요하면 loop_no와 revision을 생략한다.

## Plan의 파일 연결

`plan_02-create` tool과 `plan_12-update` tool의 `request.target="plan"`에서 `file_name`은 `context_04-get_project_info` tool의 `project.files`에 등록된 파일명의 배열을 받는다. 입력 순서를 보존한다. 수정에서 생략·`null`은 현재 값을 유지하고 `[]`는 모든 연결을 해제한다. `plan_05-get` tool의 Plan 응답과 `plan_08-list` tool의 Plan 행은 `file_name` 배열을 반환한다. 과거 리비전에 파일 연결이 기록되지 않았으면 응답에서도 `file_name`을 생략한다.

여러 파일 중 하나라도 유효하지 않거나 등록 이름이 모호하면 Plan 생성·수정 요청 전체를 거절한다. Phase 대상에 `file_name`을 넣은 요청도 거절한다. Phase 목록의 기존 `scope` 그룹은 추가 필드 없이 허용한다. Step의 `input_refs`·`output_refs`와 Plan의 `artifact_refs`는 작업과 산출물의 참조를 관리한다. Scene의 단일 파일 입력 계약은 유지한다.

이관 전의 Phase 파일 연결은 상세 조회의 `phase.legacy_file_candidates`에 원래 순서로 보존한다. 기존·신규 Plan의 작업 내용과 실제 파일을 대조해 관련 파일을 선별하고 `plan_12-update` tool로 직접 지정한다.

## 목록과 이력

Step 목록은 한 Plan 스냅샷에서만 읽으며 없는 Plan·Loop·revision은 빈 목록 대신 오류를 반환한다.

목록에 표시된 total/truncated는 조회 한도로 인한 누락을 알린다. 텍스트 길이를 기준으로 기록을 자르지 않는다. 목록 순서는 Phase 생성 시각, Plan 최신 수정 시각, revision 내림차순이며 동일 시각에는 ID로 정렬한다.

## 생성과 수정

생성의 `depends_on`은 전체 초기 배열이다. 수정의 `depends_on`만 `add`/`remove` 객체를 받는다. 생략·`null`·`{}` 및 빈 `add`/`remove`는 유지다. Step의 `input_refs`·`output_refs`는 문자열 배열을 받아 지정된 목록 전체를 교체한다. `scene_ids`·`holon_ids`·`artifact_refs`와 마찬가지로 생략·`null`은 유지하고 `[]`는 비운다.

항목은 앞뒤 공백을 제외해 비교하고 새 값은 정규화해 추가한다. 기존 항목 순서는 보존하고 새 항목은 add 순서로 뒤에 붙인다. 같은 값이 add/remove 양쪽에 있으면 양쪽 모두 건너뛰며 다른 정상 항목은 적용한다. 같은 작업 내 반복 입력은 첫 항목을 처리하고 이후 항목을 중복으로 보고한다. 비어 있는 문자열, 잘못된 종류의 의존 ID, 이미 있는 값의 추가, 없는 값의 제거는 해당 항목만 건너뛴다.

모두 반영해 저장 값이 바뀌면 `updated`다. 변경과 건너뛴 항목이 함께 있으면 `partial_success`다. 값이 그대로면 `no_change`와 `changed=false`를 반환하고 revision·시각을 유지한다. 같은 값을 다시 요청하면 `issues=[]`이고, 건너뛴 항목이 있으면 해당 항목을 모두 표시한다. Phase·Plan·Step의 업무 상태는 각 대상의 `status`에서 확인한다.

잘못된 일반 필드, 존재하지 않는 수정 대상, 예상 revision 불일치는 요청 전체 미적용이다. 자료형·입력 구조 오류도 전체 거절한다. `depends_on`에 배열 또는 알 수 없는 패치 키를 넘기거나, Step 참조에 `add`/`remove` 객체 또는 문자열이 아닌 항목을 넘기면 MCP 입력 검증에서 거절된다. 이 오류는 MCP isError=true이고, 저장소의 일반 필드 오류는 기존처럼 본문 status=error를 반환한다. 항목별 부분 성공은 `depends_on` 패치의 문자열 내용 문제에 적용된다.

```json
{"request":{"target":"step","plan_id":"plan_example","step_id":"step_4cfa2ee3887946c4967dfb844cfe8022","takeaways":"북쪽 출입을 유지한다.","design_rationale":"기존 보행 축을 살린다.","input_refs":["file: source/survey.md","named view: Entrance"],"output_refs":["layout: A-101","file: .almond/produced/261116_review/01/entrance.pdf"],"loop_no":1,"expected_revision":7}}
```

Plan의 Holon과 Scene은 실제 저장된 대상을 참조한다. `depends_on`에는 Phase의 `phase_` ID 또는 Plan의 `plan_` ID를 사용한다. Phase·Plan 간 미생성 참조·자기 참조·순환을 허용한다. 이 관계는 Step 실행을 막지 않는다.

`parent_plan`·`child_plan`은 이 Plan에만 기록하는 단방향 참조 목록이며 상대 Plan을 자동 수정하거나 참조 대상의 존재를 검증하지 않는다.

제목·상태·참조·판단 기록이 실제로 바뀌면 Plan revision을 기록하고 같은 값이면 시각/revision을 유지한다. Step과 Plan의 상태는 독립적이다. Plan 완료는 사용자가 판단한다. Step의 상태, 입출력 참조, 두 판단 필드는 각각 선택 수정하며 실제 변경이 있는 요청은 revision을 한 번 증가시킨다. 기록만 수정할 때 status를 생략할 수 있다. `expected_revision`은 선택 입력으로, 저장된 최신 revision과 다르면 수정을 거절한다.

`plan_05-get` tool에서 `include_details=true`로 Plan의 `scene_ids`와 `holon_ids`를 읽는다. 개별 Holon 상세는 `scene_05-get_holon` tool로 조회한다.

첫 Step 이후에는 같은 Plan·최신 Loop의 바로 앞 Step이 완료되어야 `running`·`completed`로 지정할 수 있다. 다른 Step이나 과거 Loop의 완료로 대체할 수 없다. 선행 조건으로 거절된 요청은 현재 선택, revision, 폴더와 Rhino 정리를 그대로 둔다.

## Step 완료

현재 연결의 활성 Plan·Loop·Step은 `plan_11-next_step` tool로만 완료한다. `plan_12-update` tool에서 그 Step에 `status="completed"`를 지정하면 `active_step_requires_next_step`과 다음 도구 안내를 반환하며 Step 필드, revision, Rhino Temp를 변경하지 않는다. 활성 Step의 일반 기록은 `status`를 빼고 수정한다.

활성 Step이 아닌 완료 요청은 `plan_12-update` tool로 함께 입력한 Step 필드와 같은 DB 트랜잭션에 저장한다. 완료 여부를 확인할 때 읽은 Loop와 revision을 저장 직전에 다시 대조한다. 그 사이 다른 수정이 저장됐다면 충돌을 반환하고 Rhino 정리를 시작하지 않는다. 실제 변경은 revision을 한 번 증가시킨다. 새로 완료 상태가 된 경우, DB 저장을 확인한 뒤 기존 로컬 Temp 트리를 정리한다. 최상위 Temp 레이어는 유지한다. 이미 완료된 Step을 재호출하거나 일반 필드만 수정해도 정리를 반복하지 않는다. 성공 응답에는 정리 내용을 표시하지 않는다.

블록 인스턴스는 배치 레이어로 정리 대상을 판단한다. 로컬 블록 정의에서는 구성원의 레이어로 판단하며, temp에 속한 구성원만 제거한다. 정의의 남은 구성원은 순서·형상·속성을 대조한다. temp 밖 인스턴스는 참조 대상·변환·속성을 대조한다. 최상위 인스턴스는 GUID도 비교한다. Rhino가 블록 정의를 수정하며 다시 지정한 중첩 구성원 GUID는 허용한다. 정리는 Worksession 참조, PlanSection의 관리 데이터 및 외부 파일을 보존한다. 현재 레이어가 삭제할 하위 레이어이면 최상위 temp 또는 사용 가능한 기존 로컬 최상위 레이어로 전환한다. 사용할 레이어가 없으면 Rhino가 기본 레이어를 추가한다. 실패 응답의 `cleanup_state`는 `not_started`, `rolled_back`, `unknown` 중 하나다. 정리를 시작한 뒤 블록 구성원이나 인스턴스의 상태를 대조할 수 없으면 `unknown`을 반환한다. `plan`과 `step`은 확인한 DB 상태를 담는다. DB 저장이 실패하면 Rhino 정리 요청을 보내지 않는다. 저장 후 Rhino 정리가 실패하면 완료한 Step과 별도로 정리 상태를 보고하며, `requires_reconciliation=true`가 반환되면 Rhino의 temp 상태를 확인한다.

## 다음 Loop 또는 연결에서 Step 인계 읽기

- `takeaways`에는 다음 작업에 전달할 결론과 확인 사항을, `design_rationale`에는 설계 결정의 이유와 근거를 작성한다. 각각 문자열을 그대로 저장하며 생략·null이면 유지하고 빈 문자열 `""`로 비운다.
- 실제로 읽은 입력과 보존한 출력은 `input_refs`·`output_refs`에 `<항목 유형>: <참조 내용>` 문자열 목록으로 넣는다. 파일은 `file: <프로젝트 루트 기준 상대경로>`, Rhino Layout은 `layout: <이름>`, Named View는 `named view: <이름>`으로 적는다. Loop 산출물은 `plan_03-execute_looping` tool 또는 `plan_11-next_step` tool의 `artifact_dir`에 둔다.
- 새 연결에서 `plan_08-list` tool로 Plan과 Step의 ID를 찾는다. `plan_05-get` tool의 `request`에 `target="step"`, `plan_id`, `step_id`, `include_details=true`를 지정한다. 이전 회차를 찾으려면 `loop_no`를 넣고, 특정 작업 시점이 필요하면 `plan_07-list_revisions` tool로 번호를 찾아 `revision`도 넣는다.
- 조회한 프로젝트 상대경로를 연결된 모델의 프로젝트 루트 기준으로 해석해 실제 파일을 연다. 안정적으로 보존한 경로를 다음 Loop의 입력으로 재사용하기 전에 파일의 존재와 내용을 확인한다. Revision은 판단 기록과 경로를 보존한다. 파일 바이트는 파일 시스템에서 관리한다.

## Step 템플릿 선택

기존 `house`, `interior`, `structure`, `drawing`, `component`와 기본값 `house`는 유지한다. 기존 Plan의 Step이나 이력을 새 템플릿으로 바꾸지 않는다. Task의 주된 목적에 따라 아래 scope를 추가로 선택할 수 있다. 범주는 배타적인 분류나 실행 권한이 아니다.

| scope | 용도 | 생성되는 Step 순서 |
|---|---|---|
| `spatial_development` | 공간 생성·구성·발전 | inspect_context → inspect_surroundings → Explore_opportunities → develop_options → develop_model_and_drawings → resolve_collisions → check_tectonic_consistency → validate_spacial_relationships → cleanup_intermediate_artifacts |
| `drawing_development` | 2D 도면으로 공간 설계 탐색·발전 | inspect_context → inspect_surroundings → explore_opportunities → develop_options → develop_design_drawings → resolve_spatial_conflicts → coordinate_drawings → validate_design_relationships → cleanup_intermediate_artifacts |
| `plan_editing` | 기존 2D 평면 편집 | inspect_plan → define_changes → edit_plan → validate_plan |
| `construction_detail` | 요청된 구축 상세 발전 | inspect_context → review_system → resolve_detail → model_detail → validate_detail |
| `model_revision` | 기존 설계·모델 수정 | inspect_context → identify_tectonic_system → diagnose_issue → define_changes → apply_changes → resolve_collisions → validate_impacts → final_validation |
| `inspection` | 변경을 전제하지 않는 검수 | define_criteria → observe → evaluate → report_findings |
| `semantic_exploration` | 공간과 주변 맥락의 해석·보고 | inspect_context → inspect_surroundings → interpret_spatial_context → report_findings |

`drawing`은 도면 생성·표현·출력 흐름이고 `plan_editing`은 기존 평면의 공간·선·치수 관계를 편집하는 흐름이다. 일반 공간 발전·모델 수정 템플릿에는 구축 상세를 자동 요구하는 Step이 없다. 검수의 report_findings는 판단·기록 단계이며 모델 수정 단계가 아니다.

새 `inspection` Plan의 Step 이름은 검수 대상과 주변 관계의 판정 기준, 필요한 형상·치수 확인, 결함의 위치·근거와 미확인 구간의 구분을 안내한다. 수정한 곳은 문제가 드러난 조건에서 다시 확인한다. 예를 들어 정면에서 가려진 벽체·슬래브 접합은 필요한 단면이나 간격을 확인할 때까지 미확인으로 기록한다.

Construction detail은 저장된 ON/OFF 필드가 없다. 해당 Task의 사용자 요청과 작업 기록·지침으로 판단하며 기본 OFF다. `construction_detail` scope를 선택했다고 사용자 요청이 생긴 것으로 간주하지 않는다. `review_system`에서는 실제 시스템 Layer면 해당 자료와 주변 조건을 확인하고, 유형 Layer면 시스템 미정으로 보고 대안을 논의한다. `resolve_detail`에서 필요한 선택을 정한 뒤 모델링한다. 일반 자료 조회 자체를 금지하는 정책은 아니다.

새 scope는 기존 registry에 누락된 이름만 추가한다. 같은 이름의 사용자 정의 scope가 이미 있으면 기존 template_scope 매핑을 보존한다. 이후 생성한 Plan의 실제 Step 목록으로 해당 매핑을 확인한다. Step 추가·삭제·템플릿 편집 API는 제공하지 않는다.

## 기존 데이터

새 스키마를 처음 열 때 빈 제목을 goal의 첫 비어 있지 않은 줄에서 최대 80자로 채운다. goal 원문은 보존한다. 실제 프로젝트의 읽기 좋은 제목 작성은 plan_12-update tool의 request.target="plan"과 title로 기록한다. 동종이 아닌 의존 참조와 Step별 활성 대상을 정리하되 Step별 이전 대상은 `_retired_step_targets`에 보존한다. 대상/의존 관계가 달라진 Plan은 새 revision을 남긴다. 기존 revision JSON은 그대로 보존하며 과거 조회에서 현재 계약에 맞는 필드만 보여준다. 타임스탬프 저장은 UTC, Plan 상세 표시는 KST다.

### 이전 작업 연결

Plan과 Phase의 `previous_id`는 같은 종류의 직전 작업 하나를 기록하며, 여러 관계를 담는 `depends_on`과 독립적이다. 생성·수정 도구와 상세 조회에 공개한다. 수정에서 null/생략은 유지, 빈 문자열은 해제이다. 같은 종류의 ID 형식만 검사하며 관계를 근거로 실행 순서나 완료를 강제하지 않는다. 과거 snapshot에 이 필드가 없으면 조회 시 null을 반환하고 저장 원문은 바꾸지 않는다. nullable 열을 추가하는 migration은 기존 데이터·상태·이력을 보존한다.


## Loop 실행과 저장

- `plan_03-execute_looping` tool은 새 회차의 첫 Step과 산출물 경로를 선택해 Step을 `running`으로 기록한다. `work.json`에 `plan_id`가 이미 있으면 `loop_already_active`와 활성 ID를 반환한다. 다른 회차의 미완료 Step은 새 시작을 막지 않는다. 새 연결의 `resume=true`는 최신 회차의 첫 미완료 Step에서 이어가며 DB 이력과 경로를 유지한다.
- `plan_11-next_step` tool은 현재 Step을 완료하고 기존 Temp 정리가 확인되면 다음 Step을 선택·시작한다. 앞에 미완료 Step이 있으면 `step_predecessor_incomplete`로 거절하고 DB와 Temp를 변경하지 않는다. 정리 후에도 최신 revision을 검사한다. 완료 Step의 기록, 새 Step, 회차 `artifact_dir`을 반환한다. Step에 Policy를 고정하지 않고 필요한 지침을 `context_01-get_policy` tool에서 고른다.
- 같은 연결에서 겹친 전환은 대기열에 넣지 않고 `step_transition_in_progress`로 거절한다. 먼저 보낸 호출이 끝나면 다음 Step을 검수한 뒤 새 전환을 요청할 수 있다. 결과 유실 후 뒤늦게 보낸 무인자 요청은 새 전환과 구별할 수 없으므로 재호출하지 않는다.
- `step_temp_cleanup_failed`이면 Step 완료는 저장됐으나 Temp 정리는 확인되지 않았고 현재 연결에서는 전환이 멈춘다. 요청을 반복하거나 바로 다른 연결로 넘어가지 않는다. 기존 `plan_05-get` tool과 `context_04-get_project_info` tool의 `layer_tree`로 Plan·Step과 Rhino의 Temp를 확인하고 정리 문제를 해결한다. 최신 회차에 실제로 미완료 Step이 남아 있을 때만 해결 후 새 연결에서 `resume=true`로 명시적 재개한다. 재개는 DB 기준이며 Temp 성공을 검증하지 않는다. 모든 Step이 완료됐다면 새 회차를 시작하거나 Plan을 자동 완료하지 않는다.
- `step_selection_unconfirmed`(`cleanup_state=confirmed`)는 완료 저장과 Temp 정리가 확인된 뒤 선택을 확인하지 못한 경우다. 조회 시 최신 판본과 일치하는 전이 영수증만 게시한다. 선택이 복구되지 않으면 모델·Plan 기록을 확인한 뒤 같은 최신 회차에 미완료 Step이 있는 경우에만 새 연결에서 `resume=true`로 이어간다. 모두 완료된 회차의 경로는 `plan_05-get` tool의 Plan 상세에서 `loop_no`를 지정해 `plan.loop_artifact_dir`로 확인한다. 정리 반복이나 새 회차·자동 Plan 완료로 대체하지 않는다.
- 모든 Step이 완료된 경우에만 `work.json`에서 `plan_id`를 제거한다. 실제 결과를 한 번 보고하고, 도면이 있으면 반환된 `artifact_dir`을 사용한다. Plan 완료와 최종 정리·PDF 안내는 사용자 확인 뒤 `plan_12-update` tool에서 별도로 처리한다.
- `plan_11-next_step` tool로 정리와 선택 저장까지 정상 종료한 같은 연결에서만, 별도 Plan 완료 후 기존 회차 폴더를 `script_01-run_project_python` tool과 `script_02-run_rhino` tool의 관리 출력에 쓸 수 있다. 작업 선택을 되살리지는 않는다. 재연결·복구, 다른 회차·선택, Step 재개는 이 근거를 이어받지 못한다. 이때 `plan_05-get` tool의 `plan.loop_artifact_dir`로 기존 파일을 찾고, 출력을 위해 새 회차를 시작하지 않는다.
- 이미 완료된 Plan의 새 회차는 사용자 확인 후 정상 종료한 같은 연결에서 `plan_12-update` tool에 `target="plan"`, `status="completed"`, 해당 `loop_no`를 명시해 승인한다. 이 승인만으로 Plan 상태나 revision을 바꾸지 않는다. 승인 근거는 연결 메모리에만 남고, 필요 폴더는 첫 허용 쓰기까지 만들지 않는다.
- 같은 판본을 조회하는 무변경 재개는 종료·승인 근거를 유지한다. 연결과 관계없이 피드백 등으로 판본이 바뀌면 이전 근거로 출력할 수 없다. 정상 종료 직후 같은 연결에서 Plan 상태만 완료로 바꾸는 첫 승인은 예외다.
- 상위 Phase의 이름만 바꾸면 회차 출력 승인에 영향을 주지 않는다. 완료 응답은 같은 연결에서 출력 승인을 확인했을 때만 내보내기를 안내한다. 승인 조회에 실패하면 완료 저장 결과를 유지하고 `message`에 확인 실패를 표시한다.
- Step UUID와 유형/이름은 별개다. 새 회차에서도 UUID·순서·유형을 보존한다. 첫 Step 외의 상태는 pending이고, 새 입출력·판단 기록은 비어 있다. 이전 결과의 유효성을 확인한 뒤 원래 경로를 input_refs로 참조한다.
- Plan의 `loop_no=0`은 아직 plan_03-execute_looping tool을 호출하지 않았다는 값이다. 실행 Loop 테이블에 0 행을 만들지 않고 00 폴더도 만들지 않는다. 기존 생성·수정 기록은 번호와 snapshot 원문을 그대로 보존하며 loop_no=0으로 조회한다.
- `generation_plan_steps`는 Step 정의, `generation_loop_steps`는 (plan_id, loop_no, step_id)별 상태·입출력·판단 기록, `generation_plan_loops`는 실제 1 이상 회차와 피드백, `generation_plan_revisions`는 (plan_id, loop_no, revision)별 전체 snapshot이다. Step 수정 revision의 별도 step_id 열로 필터한다. Plan-wide 기록의 step_id는 null이다.
- 현재 Loop의 MAX(revision)+1을 기존 BEGIN IMMEDIATE 트랜잭션 안에서 할당하고 데이터 변경과 snapshot을 함께 commit한다. 새 Loop는 revision 1부터 시작한다. 현재 Plan의 revision은 현재 Loop 최신 번호이며 전역 카운터가 아니다. 조회·무변경·일반 Rhino/Python 호출은 revision을 만들지 않는다.
- 현재보다 작은 Loop와 그 기록은 읽기 전용이다. 조회에 loop_no를 생략하면 최신 회차, revision도 생략하면 그 회차 최신 상태다. 과거 상태는 읽기 전용이다. 판단 필드가 없는 이전 Step과 revision은 두 필드를 빈 문자열로 표시하며 스냅샷 원문을 보존한다. 선택적 expected_revision은 실행 후 loop_no와 함께 검사해 서로 다른 회차의 같은 번호를 혼동하지 않는다.
- Plan 폴더 아래 01, 02처럼 회차별 출력을 저장한다. 같은 회차 안에서는 덮어쓸 수 있으며 이전 회차 내용은 새 회차 폴더로 옮기지 않는다. 실행 전은 기존 Plan 루트를 사용한다. 과거 경로 보존을 위해 실행한 Plan의 루트나 과거 Loop가 참조하는 폴더는 이름 변경하지 않는다.
- 최초 폴더 소유권, 회차, 첫 Step 시작과 전이 영수증은 한 SQLite 트랜잭션에서 저장한다. 선택 게시가 중단되면 최신 회차·판본과 첫 미완료 `running` Step이 일치할 때만 같은 선택을 복구한다. 과거 회차 또는 무효인 시작 영수증은 선택을 쓰지 않고 `stale_loop`로 거절한다. 조회하거나 반복 요청해도 새 회차를 시작하지 않는다. 이전 산출물 경로는 `plan_05-get` tool에 `loop_no`와 `include_details=true`를 지정해 조회한다. 새 연결은 별도 토큰의 `work.json`을 사용하며 이전 연결의 선택을 가져오지 않는다.
- 연결의 작업 선택이 다른 연결의 회차 진행으로 오래되면 관리되는 출력은 최신 회차 재선택까지 차단한다. 상대경로 helper는 상위/절대경로와 파일시스템 링크를 거절한다. 임의 Python/C#이나 외부 OS 파일 작업까지 샌드박스로 막는 기능은 아니므로 이전 회차 파일을 쓰지 않는 정책도 따른다. revision은 파일 바이트나 Rhino 형상 백업이 아니다.

### drawing_development

2D 도면을 설계 원본으로 공간 구성을 탐색하고 발전시킨다. 평면에 한정하지 않되 설계 질문에 필요한 평면·단면·입면만 사용한다. 3D 모델, 모든 종류의 도면, 상세 설계, Layout·출력을 일괄 요구하지 않는다. 지정 변경 중심의 `plan_editing`, 도면 생성·표현·출력 중심의 `drawing`과 구분한다.

피드백은 같은 Plan의 영향을 받은 앞 단계 판단으로 연결하며, 별도 고정 승인 Step은 추가하지 않는다. 기존 Plan의 저장된 Step과 사용자 scope 매핑은 변경하지 않는다. Python MCP 세션은 정상 종료·새 시작 후 새 템플릿을 읽으며, 실행 중인 세션에 자동 hot reload하지 않는다.
