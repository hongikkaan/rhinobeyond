# 문서 연결과 복구

## 연결할 문서

- 세션 시작·`/compact` 직후·재연결 시 현재 세션의 `rhinobeyond` MCP 도구 목록과 입력 스키마(지연 로딩 환경에서는 `context_01-get_policy` tool `policy="basic"`의 `tools_summary` 포함)를 확인해 전용 도구를 우선 사용한다. 전용 도구가 `invalid_arguments`나 런타임 오류로 실패해도 즉시 `script_02-run_rhino` tool이나 로컬 Python으로 우회하지 말고, 스키마를 확인해 유효한 인자로 **최대 3회** 재시도한다.
- 유효한 연결은 세션 내내 보존하고 재사용한다. 이미 작업 문서의 `connection_id`를 확보했다면 매 턴 `connect_01-list_up` tool이나 `connect_02-session` tool을 반복 호출하지 않는다.
- 최초 연결이나 문서 전환 시 `connect_01-list_up` tool에서 모델 경로를 비교한다. 같은 경로의 Rhino 창이 여럿이면 `host_id`까지 대조한다. `ready`는 반환된 `connection_id`를 쓰고, `available`은 `connect_02-session` tool로 연결한다. 대상이 `in_use`이면 함께 반환된 소유자 메타(`owner_client`·`owner_pid`·`owner_busy`·`owner_idle_seconds`·`takeover_eligible`)를 확인하고, 유휴(`owner_busy=false`) 연결 인계가 필요하면 `connect_02-session` tool에 `takeover=true`를 전달한다(작업 중 `owner_busy=true` 인계는 거부됨).
- `AlmondRhino`는 Rhino `AtStartup` 시 자동 초기화되므로 별도 명령 없이 저장된 문서가 광고된다. 닫힌 `.3dm`을 열어야 하면 `connect_03-start_session` tool을 쓰고, 시작 대기 상태에서는 같은 경로와 `request_id`로 결과를 조회한다. RhinoTerminal에서는 현재 바인딩된 문서를 그대로 사용한다.
- **작업 완료 창 닫기 (메모리·크래시 방지)**: `connect_03-start_session` tool로 `.3dm`을 열어 작업할 때(특히 여러 `.3dm`을 순회하는 배치 작업) 완료된 창을 동시에 쌓아 두지 않는다. 한 파일의 작업과 검증이 끝나면 다음 파일로 넘어가기 전에 `script_04-save_document` tool로 저장하고 `connect_05-close_session` tool로 해당 Rhino 창을 닫는다. 예외적으로 사용자가 교차 확인을 위해 열어 둔 공용 참조 문서(예: `Clipping_Sections.3dm`)나 Rhino GUI에 유지하도록 명시한 단일 활성 문서는 닫지 않고 유지한다.
- 연결 후에는 경로·창·`connection_id`의 대응을 기억한다. 참조 문서는 읽기·수정 대상 범위를 확인하고 필요한 것만 연다.

## 실행 결과가 불명확하거나 막힐 때

1. 도구의 응답과 `next_step_guide`에서 무엇이 미확정인지 확인한다. RhinoCode 응답이 `pending`·시간 초과라면 원래 `connection_id`와 해당 실행의 `request_id`로 `script_03-get_execution` tool을 조회한다. 시작·종료나 native 도구는 해당 도구의 복구 안내를 따른다.
2. **Rhino 명령줄 대기 vs OS/모달 대화상자**: 도구가 active command-line(활성 명령 프롬프트)에만 걸려 멈췄을 때는 `script_02-run_rhino` tool로 `_Cancel`(Esc) 1회를 시도해 복구한다. 반대로 저장 팝업, 옵션 대화상자, Worksession/파일 창 같은 OS·모달 팝업으로 막혔다면 GUI 클릭이나 Computer Use로 우회하지 말고 차단 원인과 상태를 보고하고 사용자 조치를 기다린다.
3. 읽기 조회로 실제 객체·Layout·블록·출력 파일 등 영향을 받은 대상을 대조한다. 실행 완료, 문서 변경, 설계 조건의 성립은 각각 확인한다. 일부만 적용됐으면 적용된 부분을 기준으로 나머지를 처리한다. 결과가 확인될 때까지 같은 수정을 다시 실행하지 않는다.
4. 연결 오류가 확인되면 원래 창·모델을 대상으로 상태를 확인한다. `recovering`·`unconfirmed`이면 진행 중이거나 보관된 결과부터 확인하고(네이티브 요청이 드레인된 `unconfirmed` 상태에서는 읽기 전용 `inspect_`/`context_`/`capture_` 도구로 실제 문서 상태를 먼저 대조하면 잠금이 복구됨), 연결을 잃었을 때만 연결 절차로 돌아간다. 결과를 확인할 수 없는 변경은 미확정으로 기록하고 의존하지 않는 작업을 이어간다.
5. **도구 계약 불일치(`TOOL-DECLARATIONS-CURRENT.md` 갱신 등)로 `beyond` 연결 차단 시**: `codex_host.py` 서브프로세스를 임의로 띄워 우회하지 말고, 차단 원인을 그대로 보고한 뒤 새 클라이언트 세션을 시작해 갱신된 도구 카탈로그를 로드한다.
