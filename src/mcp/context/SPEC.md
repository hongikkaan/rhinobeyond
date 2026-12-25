# 프로젝트 정보와 정책

[공개 선언](../../../TOOL-DECLARATIONS-CURRENT.md#context)의 프로젝트 도구 두 개는 저장된 문서에 연결한 세션에서 제공한다. 런타임은 선택한 문서의 binding 확인, 전송, 프로젝트 저장소 및 실행 현황을 제공한다. 프로젝트 도구는 관찰 항목과 반환 필드를 결정한다.

## 프로젝트 정보

`context_04-get_project_info` tool은 project, document, named_views, layouts, layer_tree, current_working_plan을 기본 조회한다. `option`으로 필요한 항목 또는 runtime 진단만 고른다. 연결 후 이 도구를 호출해야 관찰이 실행되며 한 호출에서 요청한 문서·뷰·레이어 정보를 한 번에 관찰한다. project는 문서 이름·경로와 연결 모델의 `is_bound_document` 일치 여부를 반환한다. `missing_required_attachments`가 비어 있지 않으면 경고와 함께 `context_06-attach_references` tool 호출을 안내하는 `next_step_guide`를 반환한다. 문서 관찰 실패와 경로 누락은 오류로 반환한다. 문서 변경·재연결 후에는 project를 다시 조회한다. document에는 단위·공차·수정 상태·수량을 제공한다. `include_ids=true`이면 문서 `runtime_serial_number`와 runtime의 `rhinocode.pipe_id`도 제공한다.

`layer_tree`는 레이어 이름을 키로 하는 중첩 객체이며 말단은 `{}`다. `option`에 `document`를 명시하면 최상위 `layer_tree`, `named_views`, `layouts`도 반환하며 뷰 항목은 이름만 담는다. 기본 조회와 `document`를 포함하지 않는 뷰 목록 조회는 뷰 ID를 포함한다.

project의 `files`는 `context_05-upsert_project_file` tool로 등록한 파일명과 설명의 카탈로그다. 파일명은 Windows 대소문자 기준으로 프로젝트 안에서 고유하며 현재 관계의 키다. 기존 DB 파일 관계는 파일명으로 이관한다. 둘 이상의 기록이 같은 이름으로 해석되면 이름 및 알려진 경로를 보고하고 이관을 중단한다. 설명이 없으면 null이다. `files_limit`은 1–500(기본 50), `files_offset`은 0 이상이다. `files_page`의 `total`과 `offset`으로 페이지를 추적한다. 다음 offset은 현재 offset에 이번 응답의 `project.files` 행 수를 더한 값이다.

`current_working_plan`은 프로젝트 공통 `database`, 선택된 작업 Plan의 `plan`, `version_no`, `read_only`를 반환한다. 선택한 Plan이 없으면 `plan`은 null이다. `plan`은 이름(`name`), `grounding`, `goal`, `takeaways`, `design_rationale`, `feedback`을 제공하며 `include_ids=true`일 때 `id`도 제공한다. `produced_location`에는 `plan_artifact_dir`와 `artifact_dir`가 있으며 미선택 경로는 null이다.

`project_root`는 절대경로이고 관리 경로는 프로젝트 상대경로다. `current_working_plan`과 `runtime`만 요청하면 문서 관찰을 건너뛴다.

프로젝트 섹션은 같은 고정 native 호출에서 `worksession_files`를 요청한다. 현재 문서 소유 Worksession의 실제 model paths에서 Windows 경로로 정규화한 활성 모델을 제외한다. 같은 파일명의 서로 다른 경로는 유지한다. 첨부 파일 경로는 프로젝트 기준 상대경로로 반환하며 다른 드라이브의 경로는 절대경로로 유지한다. 확인된 첨부 없음은 `[]`이며, 목록을 확인하지 못하면 `null`과 관측 경고를 반환한다. 첨부 관측은 읽기 전용이며 프로젝트 파일 카탈로그에 등록하거나 기록을 갱신하지 않는다.

## 정책 조회와 시작 안내

`tools/list`에서 해당 연결에 공개된 도구의 설명과 입력·출력 스키마를 조회한다. `context_01-get_policy` tool은 다섯 정규 정책 키(`basic`, `metadata`, `about-rhino`, `script_preset`, `rhinocode`)를 제공한다.
- `basic`(기본값): 공개 도구명(`beyond`는 `connect_*` 포함)·한줄 요약(`tools_summary`)과 `available_policies`.
- `metadata`: Rhino 메타데이터 키·저장 위치·값 형식·레이어/재질 규칙(`src/mcp/metadata_library.json`).
- `about-rhino`: Rhino의 Group·Block·편집 맥락과 작업 활용(`src/mcp/context/about-rhino.md`).
- `script_preset`: 작업 유형별 검증된 RhinoCode 스크립트 프리셋과 입력 규격(`src/mcp/script/presets/INDEX.md` 및 `presets/*.cs`).
- `rhinocode`: RhinoCode 코드·커맨드 실행·RhinoCommon/rhinoscriptsyntax 참고(`src/mcp/script/RHINOCODE-INSTRUCTIONS.md`).

단일 조회(`policy`) 또는 일괄 조회(`policies`, 중복 제거 후 순서 유지) 중 하나만 지정한다(둘 다 지정하면 `invalid_arguments` 오류). 단일 조회는 `guide_version`·`selected_policy`와 정책별 본문/`source_refs`를, 일괄 조회는 `guide_version`·`selected_policies`·`policies` 맵을 반환한다.

RhinoTerminal과 별도 창의 문서 전용 세션, beyond 외부 host는 `initialize.instructions`로 클라이언트 중립적 시작 안내(`context_01-get_policy` `policy="basic"` 등 조회 방법, 오프로드된 PNG/`output_path` 이미지 읽기 확인, `guide_version`)를 전달한다. 실행 시 별도로 설치한 스킬은 필요 없다.

standalone MCP의 `initialize.instructions`는 비어 있다. 공개 도구 목록과 기술 참고 자료는 `context_01-get_policy` tool로 조회한다. 연결별 시작 안내와 정책 전달은 [stdio 검사](../../../tests/integration/test_stdio_contract.py)에서 확인한다. [외부 연결기의 시작 안내](../../runtime/beyond/SPEC.md#공통-모델링-안내)

`guide_version`은 정책 키·설명·경로와 지침 파일(`about-rhino.md`, `RHINOCODE-INSTRUCTIONS.md`, `presets/*`, 존재하는 경우 `metadata_library.json`)·공개 도구명 수집용 소스의 SHA-256으로 계산한다. 내부 스냅샷은 소스 파일의 `(mtime_ns, size)` 서명으로 검증해 파일 변경 시 자동 갱신되며, 수집 중 변경되면 조회를 중단한다. `about-rhino.md`, `RHINOCODE-INSTRUCTIONS.md`, `presets/`는 wheel·sdist에 함께 배치한다.

체크아웃은 문서 연결 전용 도구 선언도 수집하고, standalone wheel은 설치된 공통 도구명만 수집한다. 검증은 정책 목록과 출처, 본문과 버전, 경로별 공개 스키마와 응답의 선택값 일치, wheel·sdist의 지침 파일을 확인한다.

도구 선언·스키마 변경은 해당 Python/MCP 세션을 정상 종료하고 새로 시작해야 `tools/list`에 반영된다. Python 안내 변경만으로 RHP 빌드나 Rhino 재시작을 요구하지 않는다.
