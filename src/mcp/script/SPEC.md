# RhinoCode 실행 계약

`script_02-run_rhino` tool와 `script_01-run_project_python` tool은 공식 RhinoCode → Rhino ScriptEditor에서 실행한다. 런타임은 연결된 Rhino·저장 문서를 확인하고 호출별 완료 근거를 관리한다. 입력 사용법은 각 실행 도구의 `tools/list` 설명 전문과 schema를 따른다. RhinoCode 실행·RhinoCommon/rhinoscriptsyntax 참고 지침은 `context_01-get_policy tool(policy="rhinocode")`로, 내장 C#/Python 스크립트 프리셋 카탈로그는 `context_01-get_policy tool(policy="script_preset")`로 조회한다. 고정 관찰과 캡처는 [Inspect](../inspect/SPEC.md)와 [Capture](../capture/SPEC.md)를 따른다.

## 문서 저장

`script_04-save_document` tool은 연결된 기존 `.3dm` 전체를 같은 경로에 비대화식 저장한다. beyond는 `connection_id`로 연결을 지정한다.
저장되지 않은 문서·readonly·binding 불일치·활성/불명 editor는 쓰기 전에 거절한다.
확인 결과는 saved=true와 실제 modified boolean이고, 결과 불명은 saved=null 및 requires_reconciliation=true다. SaveAs·명령/Enter·자동 재시도·완료 보호 해제는 제공하지 않는다.

## 실행 경로와 언어

| language | 실행 계약 |
|---|---|
| `csharp` | `csharp-script`와 같은 공식 C# statement body. 이전 공개 Run 클래스 형식은 지원하지 않음 |
| `python` | 기본값. 공식 RhinoCode Python 3. 동기 본문에 `doc`, `result`, `artifact_dir`, `project_root` 제공 |
| `python2` | 해당 Rhino에서 확인된 공식 Python 2 실행 |
| `csharp-script` | 공식 C# statement body. Run 클래스를 감싸지 않고 `doc`, `result_json` 사용 |
| `command` | 확인된 ScriptRunner 문맥에서 완전한 Rhino command macro 실행 |

공식 모드는 해당 Rhino의 `StartScriptServer`와 현재 runtime capability를 요구한다. `rhinocode list --json`의 정확한 pipeId·프로세스 identity·문서를 확인하고 그 pipe를 `--rhino`로 지정한다. pipe와 RhinoBeyond A–J 슬롯은 서로 다른 식별자다. 첫 Rhino나 PID 추정으로 대상을 선택하지 않는다.

패키지는 연결 runtime의 callback을 사용하며 외부 연결기 구현을 import하지 않는다. CLI는 공통 `owned_process` supervisor를 통해 shell 없는 인자 배열로 실행한다. Rhino UI-thread handler 안에서 외부 CLI를 기다리지 않는다.

프로젝트 Python은 선택한 Plan의 산출물 폴더를 cwd로 사용한다. 일반 스크립트는 프로젝트 루트를 사용한다. Rhino wrapper는 cwd와 프로젝트·모델·산출물 환경을 일시 적용하고 복구한다.
외부 worker venv 실행기는 제거했으며, 그 패키지를 Rhino Python에 자동 설치하지 않는다.
timeout은 두 공개 도구 모두 실행 종료가 아닌 대기 한도다.
공통 runtime의 기본 대기 정책은 요청값을 유지한다. beyond의 external worker는 구성 훅에서 첫 완료 근거 대기를 `min(timeout_seconds, 60)`으로 제한한다. 기본 60초와 더 짧은 요청은 유지하며, 더 긴 실행은 durable `request_id`를 포함한 pending으로 먼저 반환하고 `script_03-get_execution` tool로 같은 요청을 조회한다. 이 상한은 준비·파일 I/O까지 포함하는 실행 시간 제한이 아니다. 문서 전용 Terminal·시작기에는 이 외부 대기 정책을 적용하지 않는다.

통합 실행·스크립팅 참고는 `src/mcp/script/RHINOCODE-INSTRUCTIONS.md`(`policy="rhinocode"`)에, 반복 작업 프리셋은 `src/mcp/script/presets/`(`policy="script_preset"`)에 둔다.
정책 스냅샷은 이 파일들의 `(mtime_ns, size)`를 추적해 변경 시 자동 갱신하므로 연결 도중 개인 설치본이나 외부 네트워크 내용으로 지침이 오염되지 않는다. `!` 접두어·`Pause`·대화형 선택·모달 대화상자는 금지하며, 직접 Worksession 명령의 입력 대기·문서 교체 옵션은 실행 전에 거부한다. `recovering`에서는 기존 실행을 조회한다. `ready`에서 비모달 명령행 입력 대기가 확인된 경우에만 `language="command"`, `script="_Cancel"`을 1회만 전송해 복구한다.

## 문서 identity와 실행 범위

전송 전 bound PID·시작 identity·pipe·저장 경로를 확인한다. 생성한 동기 wrapper는 실행 직전 문서 runtime serial과 경로를 다시 확인하고 명시적인 `doc`를 사용한다. 이 wrapper는 허가된 사용자 코드의 실행 문맥이며 sandbox가 아니다.

비동기 문서 변경·프롬프트·백그라운드 writer는 완료 계약 밖이다. 전송 뒤 다른 transport로 fallback하거나 같은 코드를 자동 재실행하지 않는다. 일반 설계 질문은 관련 면적·치수·관계를 한 번의 Python/C# 실행에서 함께 계산할 수 있다. 고정 블록 조회는 그 관찰 보장이 필요할 때 사용한다.

## journal과 완료 판정

CLI 실행 전에 token·operation·request·nonce·source hash·target process/document·생성 파일과 자식 프로세스 identity를 포함한 durable journal을 남긴다. **정확히 일치하는 최종 wrapper receipt와 CLI 프로세스 종료 확인이 모두 있어야 완료**다. stdout·exit code·대기 timeout만으로 완료를 판정하지 않는다.

`owned-v1` supervisor는 자기 PID·시작 시각과 정확한 요청 owner를 `child.json`에 먼저 기록한다. 부모는 소유 process handle과 대조한 뒤 `dispatch.json`으로 전송을 허가한다. 승인 전에 부모가 종료되면 명령을 보내지 않고 미전송 근거를 남긴다. 승인 후 부모가 journal의 child를 갱신하기 전에 종료되어도 Python 복구와 Engine fence는 같은 sidecar를 검증한다. supervisor는 Windows kill-on-close job으로 자기 CLI 자손만 소유하므로 supervisor 종료 확인이 CLI 생존을 놓치지 않는다. 실행 중인 Rhino는 이 job의 구성원이 아니며, CLI 종료는 Rhino 실행 취소·Undo·완료를 뜻하지 않는다. 실제 native receipt 또는 정확한 미전송 근거가 계속 필요하다. 구형 journal은 기존 child identity 방식으로 읽는다. 저장 후 종료의 별도 Exit dispatch도 같은 primitive를 사용한다.

작업 경로가 필요한 호출은 공유 DB gate 아래 Plan·버전·경로를 한 번 읽고 호출의 immutable snapshot으로 유지한다. 인자 준비·환경·Bridge 전송·RhinoCode와 project Python cwd는 이 snapshot을 공유한다. native 고정 조회처럼 작업 경로를 사용하지 않는 호출은 workspace DB를 읽지 않는다. 미확정 산출물 writer의 기존 artifact fence는 그대로 유지한다.

두 실행 도구와 `script_03-get_execution` tool은 본문 실행이 끝나고 CLI 종료가 확인되면 정상 상태를 `executed`로 반환한다. 스크립트가 기록한 stdout과 `result`는 별도로 읽는다. Engine이 검증하는 v1 `complete.json`의 `success`는 읽을 때 `executed`로 해석한다.

최종 receipt는 결과 표시 한도와 독립적이며 실행·cleanup·Undo·결과 직렬화 오류를 구분한다. 반환 데이터를 표현하지 못해도 실행 근거는 남긴다. RequestBatch는 공식 CLI 실행을 native 요청과 별도로 관리하며 native sequence나 native-finally 응답을 합성하지 않는다.

Python·C# 오류 진단은 ASCII JSON으로 직렬화된 바이트 수로 제한한다. 부모·자식 receipt가 최종 64 KiB를 넘으면 diagnostics_truncated와 축약 진단을 남기고 identity·실행/부분 적용 상태·Undo·결과 근거를 보존한 완료 receipt를 기록한다. 부모와 공개 결과 조회에도 잘림 표시를 전달하며 진단 잘림을 성공이나 rollback으로 바꾸지 않는다.

ProjectRuntime, native release/drain과 종료 세션 회수는 durable external-execution fence를 확인한다. 실행 중·누락·손상 receipt는 worker가 종료돼도 재사용과 회수를 막는다. 자식 프로세스에 접근하지 못한 것은 종료 근거가 아니다. 대상 Rhino가 확실히 종료됐다면 지연 실행 가능성이 없으므로 정상적인 종료 세션 회수 조건으로 처리한다.

대기 timeout은 CLI를 종료하거나 재실행하거나 파일을 지우지 않는다. 늦게 도착한 정확한 결과를 조회해 pending·finishing·completed·unconfirmed를 구분한다. CLI에만 있던 불확실성이 해소돼도 무관한 native 불확실성은 유지한다. 무효화된 외부 binding은 재연결 필요로 표시하며 임의로 되살리지 않는다.
외부 호출은 비공개 MCP metadata의 caller ID와 runtime operation ID를 연결하며, RhinoCode 실행 request ID는 별도로 생성한다. worker 응답 지연 시에는 현재 operation과 일치하는 durable 요청을 확인한 경우에만 보관 상태를 반환한다. ID가 아직 저장되지 않았거나 native 결과가 불확실하면 이전 실행 ID를 대신 반환하지 않는다. 원래 worker 호출과 runtime 정리가 끝날 때까지 예약·파일·native fence를 유지한다.

## Undo와 실패

wrapper는 자신이 소유한 0이 아닌 Undo record만 종료한다. 사용자 코드 실패는 앞선 작업의 자동 Undo를 뜻하지 않는다. 부분 적용·실행 오류·결과 표시 오류는 서로 다른 상태다. command 모드는 bound 문서에서 동기 완료가 확인되는 실행 문맥에 한정하며 event pumping으로 완료를 추정하지 않는다.

재료·레이어·자산·교환·capture의 내부 recipe는 공개 실행 도구의 호출부가 아니다.
이 경로의 `ManagedFiles`, `guids`와 반환 한도는 [Bridge 반환 계약](../../bridge/SPEC.md#private-bridge-c-recipe-반환값)을 따른다.
공개 소스 실행은 그 전송으로 fallback하지 않는다. `result_error`만으로 실제 변경이 취소됐다고 해석하지 않는다.

## 완료 결과 조회

`script_03-get_execution` tool은 같은 실행의 상태·결과를 재실행 없이 조회한다. request_id를 생략하면 현재 연결의 최근 실행을 읽는다. ID를 지정하면 보관 경로와 전체 ID가 일치한 기록으로 연결을 확인하고, 그 기록에 해당하는 완료 근거를 조회한다. `result_fields`, offset/limit와 결과·stdout 선택을 통해 필요한 부분만 조회한다.

최초 실행 응답은 배열 또는 최상위 list 필드마다 20항목, 최상위 문자열은 4096문자까지 반환한다.
명시적 후속 조회의 offset/limit는 배열에는 항목, 문자열에는 문자 단위다. 문자열을 JSON으로 추정해 다시 파싱하지 않는다. Python의 구조화 결과는 `result`에 dict/list를 직접 대입한다.

정상 완료 응답은 결과·페이지·요청한 로그·복구 상태를 반환한다. 로그 요청 시 `diagnostics`에서 확인 가능한 보관량·잘림·읽기 오류를 확인한다. 기존 연결의 보관 결과를 복구할 때는 실행 대상과 Rhino 프로세스 생존 여부도 `diagnostics`에 포함한다. `include_diagnostics=true`는 CLI 종료·Undo·호출 식별 근거를 추가한다. 미확정·실패·부분 적용 응답은 확인 가능한 진단을 포함한다.

공개 응답 projection은 원본 journal을 읽고 정합한 뒤 적용한다. journal 저장·fence·완료 판단·worker schema 검사를 바꾸지 않는다. 클라이언트 재시작 후에는 정확한 request_id로 보관 파일을 조회할 수 있으며 이 경로는 Rhino를 재연결하거나 실행하지 않는다.

## 관찰과 자산 준비의 경계

뷰포트·Layout의 캡처와 인쇄 표현 검사는 [Capture](../capture/SPEC.md)를 따른다.

자산 준비의 사본 관찰·명시 편집·검증과 3DM·2D 발행은 [자산 계약](../asset/SPEC.md)을 따른다. 준비 단계의 이미지·실행 완료와 라이브러리 등록 완료는 각각 확인한다.

## 검증과 전달

오프라인에서는 연결 소유권, 시간 초과·취소 뒤 늦은 결과 조회, 요청 신원이 불명확할 때 재실행 차단, 실제 worker와 공개 카탈로그의 일치를 검사한다. Rhino에서의 언어별 실행·실패·Undo/Redo·복구는 별도 통합 검수 대상이다. [개발 검사 안내](../../../tests/README.md)

[루트 작업 지침](../../../AGENTS.md)에 따라 사용자 모델·DB·다른 변경을 보존한다. RHP 빌드·파일 배치·등록·실제 로드·모델링 검증은 각각 다른 증거다. 프로토콜 검사만으로 설계 판단이나 실제 문서의 인쇄 표현이 검증됐다고 보고하지 않는다.

공식 실행 인터페이스 참고: [Rhino scripting CLI](https://developer.rhino3d.com/guides/scripting/advanced-cli/), [비동기 실행](https://developer.rhino3d.com/guides/scripting/advanced-async/), [PrintDisplay](https://docs.mcneel.com/rhino/8/help/en-us/commands/printdisplay.htm).
