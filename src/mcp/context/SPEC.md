# 프로젝트 정보와 정책

[공개 선언](../../../TOOL-DECLARATIONS-CURRENT.md#context)의 프로젝트 도구 두 개는 저장된 문서에 연결한 세션에서 제공한다. 런타임은 선택한 문서의 binding 확인, 전송, 프로젝트 저장소 및 실행 현황을 제공한다. 프로젝트 도구는 관찰 항목과 반환 필드를 결정한다.

## 프로젝트 정보

`context_04-get_project_info` tool은 project, document, named_views, layouts, layer_tree, current_plan_loop_step을 기본 조회한다. `option`으로 필요한 항목 또는 runtime 진단만 고른다. 연결 후 이 도구를 호출해야 관찰이 실행되며 한 호출에서 요청한 문서·뷰·레이어 정보를 한 번에 관찰한다. project는 문서 이름·경로와 연결 모델의 `is_bound_document` 일치 여부를 반환한다. 문서 관찰 실패와 경로 누락은 오류로 반환한다. 문서 변경·재연결 후에는 project를 다시 조회한다. document에는 단위·공차·수정 상태·수량을 제공한다. `include_ids=true`이면 문서 `runtime_serial_number`와 runtime의 `rhinocode.pipe_id`도 제공한다.

`layer_tree`는 레이어 이름을 키로 하는 중첩 객체이며 말단은 `{}`다. `option`에 `document`를 명시하면 최상위 `layer_tree`, `named_views`, `layouts`도 반환하며 뷰 항목은 이름만 담는다. 기본 조회와 `document`를 포함하지 않는 뷰 목록 조회는 뷰 ID를 포함한다.

project의 `files`는 `context_05-upsert_project_file` tool로 등록한 파일명과 설명의 카탈로그다. 파일명은 Windows 대소문자 기준으로 프로젝트 안에서 고유하며 현재 관계의 키다. 기존 DB 파일 관계는 파일명으로 이관한다. 둘 이상의 기록이 같은 이름으로 해석되면 이름 및 알려진 경로를 보고하고 이관을 중단한다. 설명이 없으면 null이다. `files_limit`은 1–500(기본 50), `files_offset`은 0 이상이다. `files_page`의 `total`과 `offset`으로 페이지를 추적한다. 다음 offset은 현재 offset에 이번 응답의 `project.files` 행 수를 더한 값이다.

`current_plan_loop_step`은 프로젝트 공통 `database`, 선택 회차의 `plan`, `step`, `loop_no`, `read_only`를 반환한다. 선택한 Plan 또는 Step이 없으면 해당 값은 null이다. `plan`과 `step`은 각각 이름과 목표를 제공하며 `include_ids=true`일 때 `id`도 제공한다. `takeaways`와 `design_rationale`은 Step에만 있으며, 저장된 Step 목표가 없으면 `step.goal`은 빈 문자열이다. `produced_location`에는 `plan_artifact_dir`와 `artifact_dir`가 있으며 미선택 경로는 null이다.

`project_root`는 절대경로이고 관리 경로는 프로젝트 상대경로다. `current_plan_loop_step`과 `runtime`만 요청하면 문서 관찰을 건너뛴다.

프로젝트 섹션은 같은 고정 native 호출에서 `worksession_files`를 요청한다. 현재 문서 소유 Worksession의 실제 model paths에서 Windows 경로로 정규화한 활성 모델을 제외한다. 같은 파일명의 서로 다른 경로는 유지한다. 첨부 파일 경로는 프로젝트 기준 상대경로로 반환하며 다른 드라이브의 경로는 절대경로로 유지한다. 확인된 첨부 없음은 `[]`이며, 목록을 확인하지 못하면 `null`과 관측 경고를 반환한다. 첨부 관측은 읽기 전용이며 프로젝트 파일 카탈로그에 등록하거나 기록을 갱신하지 않는다.

## 정책 조회와 시작 안내

`tools/list`에서 해당 연결에 공개된 도구의 설명과 입력·출력 스키마를 조회한다. `context_01-get_policy` tool의 기본값 `basic`은 공통 도구명과 `available_policies`를 반환한다. `metadata`는 메타데이터 키·저장 위치·값 형식, `rhinocode`는 코드·명령 실행 지침, `rhino_scripting`은 내장 스크립팅 본문과 참고자료를 제공한다.

RhinoTerminal과 별도 창의 문서 전용 세션, beyond 외부 host는 `initialize.instructions`로 서버 소개, 기술 참고 자료 조회 방법과 `guide_version`을 전달한다. 실행 시 별도로 설치한 스킬은 필요 없다.

standalone MCP의 `initialize.instructions`는 비어 있다. 공개 도구 목록과 기술 참고 자료는 `context_01-get_policy` tool로 조회한다. 연결별 시작 안내와 정책 전달은 [stdio 검사](../../../tests/integration/test_stdio_contract.py)에서 확인한다. [외부 연결기의 시작 안내](../../runtime/beyond/SPEC.md#공통-모델링-안내)

`guide_version`은 정책 키·설명·경로와 지침 파일·공개 도구명 수집용 소스·스크립팅 자료의 SHA-256으로 계산한다. 스냅샷 수집 중 변경하면 조회를 중단한다. 기존 정책 조회는 `guide_version`과 `selected_policy`를 반환한다. `metadata`와 `rhinocode`의 `source_refs`, `rhino_scripting`의 `scripting_skill.sources`에서 출처 경로와 해시를 확인한다.

새 세션에서 첫 설계 판단 전에 `fundamental`의 `drawing-analysis`와 `space-and-assembly` 본문을 각각 읽는다. 회차나 Step마다 반복하지 않는다. `framework`와 `workflow`는 작업에 맞게 고른다. 기술 참조인 `policy`를 포함해 호출당 하나만 고른다. 지침 조회는 `selected_guide`, 원문 `text`, `source_refs`, `guide_version`을 반환한다. 참조 그림은 PNG 이미지 또는 SVG 첨부로 같은 응답에 들어 있다. `src/mcp/context/guides` 원문은 wheel·sdist에 함께 배치한다.

체크아웃은 문서 연결 전용 도구 선언도 수집하고, standalone wheel은 설치된 공통 도구명만 수집한다. 검증은 정책 목록과 출처, 본문과 버전, 경로별 공개 스키마와 응답의 선택값 일치, wheel·sdist의 지침 파일을 확인한다.

문서·도구 설명 변경은 해당 Python/MCP 세션을 정상 종료하고 새로 시작해야 적용된다. Python 안내 변경만으로 RHP 빌드나 Rhino 재시작을 요구하지 않는다.
