# 문서 연결과 복구

## 연결할 문서

- 세션 시작·`/compact` 직후·재연결 시 현재 세션의 `rhinobeyond` MCP 도구 목록과 입력 스키마(지연 로딩 환경에서는 `context_01-get_policy` tool `policy="basic"`의 `tools_summary` 포함)를 확인해 전용 도구를 우선 사용한다. 오류를 스크립트나 로컬 Python으로 우회하지 않는다. 읽기 또는 실행 전 거절이 확인된 경우에만 스키마를 확인해 유효한 인자로 최대 3회 재시도한다. 부분 적용·미확정이면 재전송하지 않는다.
- 유효한 연결은 세션 내내 보존하고 재사용한다. 이미 작업 문서의 `connection_id`를 확보했다면 매 턴 `connect_01-list_up` tool이나 `connect_02-session` tool을 반복 호출하지 않는다.
- 최초 연결이나 문서 전환 시 `connect_01-list_up` tool에서 모델 경로를 비교한다. 같은 경로의 Rhino 창이 여럿이면 `host_id`까지 대조한다. `ready`는 반환된 `connection_id`를 쓰고, `available`은 `connect_02-session` tool로 연결한다. 대상이 `in_use`이면 함께 반환된 소유자 메타(`owner_client`·`owner_pid`·`owner_busy`·`owner_idle_seconds`·`takeover_eligible`)를 확인하고, 유휴(`owner_busy=false`) 연결 인계가 필요하면 `connect_02-session` tool에 `takeover=true`를 전달한다(작업 중 `owner_busy=true` 인계는 거부됨).
- `RhinoBeyond`는 Rhino `AtStartup` 시 자동 초기화되므로 별도 명령 없이 저장된 문서가 광고된다. 닫힌 `.3dm`을 열어야 하면 `connect_03-start_session` tool을 쓰고, 시작 대기 상태에서는 같은 경로와 `request_id`로 결과를 조회한다. RhinoTerminal에서 시작한 CLI도 현재 연결의 문서와 작업 대상을 대조한다.
- **구상·보완**. 창을 쓰지 않았으면 아무 연결 관리 호출도 하지 않는다. 읽기 전용 파견이 직접 확보한 전용 beyond 연결만 진행 중·미확정 작업이 없을 때 `connect_04-disconnect` tool로 해제하고 `released=true`를 확인한다. 창을 썼으면 창 유지와 연결 해제 여부를 보고한다. 저장이나 창 종료를 요청하지 않는다. 기존 사용자·공용 연결과 Terminal·대화형 세션은 유지한다.
- **실행·정리**. 비대화형 실행(중간 검토 포함)과 여러 파일을 순회하는 배치는 변경 시 `script_04-save_document` tool의 저장 성공을 확인한다. 저장과 종료를 허가받은 작업 창만 응답 또는 다음 파일 이동 전에 `connect_05-close_session` tool로 닫는다. 이 요청도 문서 저장을 포함한다. 직접 대화의 활성 창과 공용 참조 창은 유지한다.
- 연결 후에는 경로·창·`connection_id`의 대응을 기억한다. 참조 문서는 읽기·수정 대상 범위를 확인하고 필요한 것만 연다.

## 같은 Rhino 창에서 Worksession 활성 파일 전환

참조를 보기만 할 때는 활성 파일을 바꾸지 않는다. `context_04-get_project_info` tool(`option=["project"]`)의 `worksession_files`와 `missing_required_attachments`를 확인하고 필요한 경우 `context_06-attach_references` tool을 사용한다. 첨부 모델은 읽기 전용이다.

사용자가 같은 창을 유지하면서 편집 대상을 바꾸려면 다음 순서를 따른다.

1. **기존 문서 마무리**. 진행 중인 작업과 미확정 결과를 먼저 확인한다. 기존 모델 경로·창·Plan·회차를 기록하고 편집한 문서는 `script_04-save_document` tool로 저장 성공을 확인한다. `connect_04-disconnect` tool의 `released=true`를 확인한다. 이때 Rhino 창은 유지한다.
2. **활성 모델 교체**. Rhino 8에서는 사용자가 Worksession 관리자에서 세션을 열거나 첨부된 대상 `.3dm`을 활성화한다. 연결된 스크립트에서 `_-Worksession _Current`로 옵션을 탐색하거나 화면 갱신을 끄지 않는다. 저장·충돌 확인이 나타나면 사용자 판단을 기다린다.
3. **새 연결 확인**. `connect_01-list_up` tool에서 기존 창과 대상 절대경로를 함께 대조하고 `connect_02-session` tool로 새 연결을 얻는다. 기존 연결 ID는 폐기한다. 이전 파일만 보이거나 다른 창이면 수정하지 않는다.
4. **파일별 Plan 확인**. `context_04-get_project_info` tool(`option=["project","current_working_plan"], include_ids=true`)로 `is_bound_document`와 활성 파일·첨부·선택된 회차를 확인한다. `plan_05-get` tool의 `file_name` 목록에 대상 파일이 있는지 확인한다. 불일치하면 `plan_08-list` tool(`target="plan"`)에서 대상 파일과 작업 목표를 대조한다. 대상 Plan·회차를 확정한 뒤 `plan_03-set_working` tool이 반환한 해당 회차 폴더를 쓴다. 이전 모델의 작업 폴더와 객체 ID를 이어 쓰지 않는다.

## 실행 결과가 불명확하거나 막힐 때

1. 도구의 응답과 `next_step_guide`에서 무엇이 미확정인지 확인한다. RhinoCode 응답이 `pending`·시간 초과라면 원래 `connection_id`와 해당 실행의 `request_id`로 `script_03-get_execution` tool을 조회한다. 시작이나 native 도구는 해당 도구의 복구 안내를 따른다.
   - 저장이 미확정이면 다시 저장하거나 닫지 않고 실제 문서와 실행 결과를 확인한다. 종료 요청의 `closing`·`unconfirmed`는 같은 연결과 같은 종료 `request_id`로 조회한다. 저장 조회용 `save_request_id`가 있으면 그 값으로 `script_03-get_execution` tool을 조회한다. `completed`를 확인해야 종료 성공이다. 거절·저장 실패는 원인을 보고한다.
2. **Rhino 명령줄 대기 vs OS/모달 대화상자**: `recovering`이면 기존 연결과 실행 ID로 `script_03-get_execution` tool을 조회한다. 새 명령이나 `_Cancel`을 보내지 않는다. `ready` 상태에서 비모달 명령줄 입력 대기만 확인됐을 때는 `script_02-run_rhino` tool로 `_Cancel`(Esc) 1회를 시도해 복구한다. 반대로 저장 팝업, 옵션 대화상자, Worksession/파일 창 같은 OS·모달 팝업으로 막혔다면 GUI 클릭이나 Computer Use로 우회하지 말고 차단 원인과 상태를 보고하고 사용자 조치를 기다린다.
3. 읽기 조회로 실제 객체·Layout·블록·출력 파일 등 영향을 받은 대상을 대조한다. 실행 완료, 문서 변경, 설계 조건의 성립은 각각 확인한다. 일부만 적용됐으면 적용된 부분을 기준으로 나머지를 처리한다. 결과가 확인될 때까지 같은 수정을 다시 실행하지 않는다.
4. 연결 오류가 확인되면 원래 창·모델을 대상으로 상태를 확인한다. `recovering`·`unconfirmed`이면 진행 중이거나 보관된 결과부터 확인하고(네이티브 요청이 드레인된 `unconfirmed` 상태에서는 읽기 전용 `inspect_`/`context_`/`capture_` 도구로 실제 문서 상태를 먼저 대조하면 잠금이 복구됨), 연결을 잃었을 때만 연결 절차로 돌아간다. 결과를 확인할 수 없는 변경은 미확정으로 기록하고 의존하지 않는 작업을 이어간다.
5. **도구 계약 불일치(`TOOL-DECLARATIONS-CURRENT.md` 갱신 등)로 `beyond` 연결 차단 시**: `codex_host.py` 서브프로세스를 임의로 띄워 우회하지 말고, 차단 원인을 그대로 보고한 뒤 새 클라이언트 세션을 시작해 갱신된 도구 카탈로그를 로드한다.
