# RhinoCode 실행

`script_02-run_rhino` tool는 선택한 연결의 Rhino ScriptEditor에서 코드를 실행합니다. 해당 Rhino에서 `StartScriptServer`가 켜져 있어야 합니다. `context_04-get_project_info` tool을 `option=["runtime"]`으로 호출한 뒤 `runtime.rhinocode`에서 사용 가능 여부를 확인합니다.

- `script`에는 실행할 소스를 넣습니다. `language`는 `python`(Python 3), `python2`, `csharp` 또는 `csharp-script`, `command` 중에서 선택합니다. `command`일 때는 Rhino 커맨드 문자열을 넣습니다.
- Rhino의 PID, 포트, 연결 토큰과 문서는 런타임이 연결별로 관리합니다. 소스에 다른 Rhino 프로세스나 문서의 식별자를 복사하지 않습니다.
- 관찰한 문서 단위·공차·객체 ID를 사용합니다. API 작성 참고가 필요하면 `context_01-get_policy tool(policy="rhino_scripting")`, 객체 키 사전은 `context_01-get_policy tool(policy="metadata")`로 조회합니다.
- 산출물 파일은 `plan_03-execute_looping` tool이 선택한 회차 폴더에 작성합니다. `script_01-run_project_python` tool도 연결된 Rhino의 Python 3에서 실행하며 이 폴더를 작업 디렉터리로 사용합니다. 외부 worker의 가상환경 패키지가 Rhino에도 있다고 가정하지 않습니다.
- 최종 PDF 등은 최신 회차를 `plan_11-next_step` tool로 정상 종료한 같은 연결에서, 사용자 확인 후 `plan_12-update` tool로 Plan을 완료한 뒤 기존 회차 폴더에 출력합니다. 재연결 또는 전환 미확정으로 관리 출력이 없다면 `plan_05-get` tool의 Plan 상세에서 해당 `loop_no`의 `plan.loop_artifact_dir`을 확인합니다. 출력을 위해 새 회차를 시작하지 않습니다.
- 코드와 커맨드는 실제 문서를 변경할 수 있습니다. 응답의 `executed`는 본문 실행 완료를 나타냅니다. 부분 변경의 롤백 여부와 문서 저장 여부는 별도로 확인합니다. 저장은 요청된 경우 `script_04-save_document` tool로 수행합니다.
- 시간 초과·취소 후에는 반환된 `request_id`로 `script_03-get_execution` tool을 조회하고 문서 상태를 확인합니다. 완료 여부가 불확실한 변경을 자동으로 반복하지 않습니다. 요청 ID는 개별 실행 결과 식별자이므로 연결이 유지돼도 실행마다 달라집니다.
