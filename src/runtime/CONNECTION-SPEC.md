# Almond 연결 경로와 호환 식별자

사용자 용어는 [GLOSSARY](../../GLOSSARY.md)를 따른다. 연결 경로는 요청이 실제로 지나가는 프로그램으로 구분한다. 대화를 Codex에서 열었다는 사실만으로 직접 연결이 되지는 않는다.

| 사용 경로 | MCP 서버 이름 | 시작·진입점 | Rhino 쪽 플러그인 | 연결 방식 |
|---|---|---|---|---|
| RhinoTerminal | `Almond` | `RhinoTerminal On` → `almond` → `terminal_almond.ps1` → `codex.ps1` → `mcp_server.py` | `RhinoAlmondBridge` | 시작할 때 문서·슬롯·token이 정해짐. 문서 전용 `rhino_session` MCP 사용 |
| 외부 Codex 직접 연결 | `beyond` | 저장된 `rhino` 등록 또는 Codex CLI 실행별 설정 → `src/beyond/codex_host.py` | `AlmondRhino` | `connect_02-session` tool 또는 `connect_03-start_session` tool에서 받은 `connection_id`를 대화가 보관하고 문서 대상 호출마다 전달 |

RhinoTerminal은 Codex `/exit`로 세션을 종료하고 `RhinoTerminal Off`로 터미널을 닫는다.
beyond는 `connect_04-disconnect` tool로 연결을 해제하며 Rhino 문서를 저장하거나 닫지 않는다.
beyond에서 Rhino까지 종료할 때는 연결을 유지한 채 `connect_05-close_session` tool에 종료 시도별 `request_id`와 원래의 `connection_id`를 전달한다. 결과 재조회에도 두 값이 필요하다. 이 도구는 변경·읽기 전용·저장 경로·프로세스와 문서 identity를 확인하고 공식 RhinoCode `_Save`로 기존 파일명에 저장한 뒤 정확한 완료를 기다린다. 동일 문서의 `modified=false` 확인 후 별도 UI 스레드 guard가 문서·worker·binding과 변경 여부를 다시 확인하고 `_-Exit`로 정상 종료한다. 저장 실패·완료 불명확·문서 변경 시 Exit를 보내지 않는다. 저장 여부 선택이나 자동 No 응답, 강제 종료는 없다.

`completed`는 저장과 Rhino 프로세스 종료, worker 종료 및 연결 소유권 해제를 확인한 결과다. 동일 `request_id` 재호출은 보관된 결과 조회이며 저장·종료를 재실행하지 않는다. 요청 ID별 OS 잠금과 대상별 보관 기록은 여러 beyond host 사이의 중복 실행을 막는다. 종료 지연 중에는 기존 worker·native binding·host lease를 유지하며, 정확한 Rhino와 CLI 프로세스 종료를 확인한 뒤 worker를 정상 종료하고 소유권을 해제한다. 호스트 재시작 후에는 기록과 프로세스·lease 근거로 결과만 확인한다. 확실한 미전송은 거부로 정리하고, 불확실한 전송은 완료 근거가 생길 때까지 보관한다. Save의 늦은 완료가 확인돼도 뒤늦게 Exit를 자동 전송하지 않는다.

`connect_04-disconnect` tool 성공 응답의 `pid`·`model_path`는 해제한 대상을 식별하며 후속 안내는 해당 문서에 다시 연결한 뒤 `connect_05-close_session` tool을 쓰도록 한다. 해제가 미확정이면 종료 안내를 성공 응답으로 제공하지 않는다. RhinoTerminal의 `/exit`·`Off`는 기존 문서 전용 세션/터미널 종료 의미를 유지한다.

[문서 전용 Codex 실행](#문서-전용-codex-실행) · [Dot 클라이언트](beyond/SPEC.md#dot-클라이언트-사용)

## 기존 시작 경로

문서 실행과 설정 원본은 `src/runtime`에 둔다. 별도 창과 RhinoTerminal은 기존 슬롯 표시와 잠금을 `src/mcp/runtime/data`에 공유한다.

`src/mcp/runtime`의 시작·정리·Dashboard 버튼과 `dashboard.ps1`, `src/engine`의 기존 버튼은 기존 경로를 쓰는 사용자를 위해 새 런처로 전달한다. 체크아웃 전용 `almond_mcp.runtime.desktop_runtime` import는 기존 데스크톱 설정에 필요하므로 같은 구현을 읽는다. 기존 외부 MCP 설정의 `src/beyond/codex_host.py`는 `src/runtime/beyond/codex_host.py`를 실행한다.

## 공통 구현과 유지하는 계약

`codex_host.py`는 클라이언트별 지연 시작과 연결별 worker 생명주기를 조정한다.
`mcp_server.py`는 CLI 진입점과 문서 전용 도구를 등록하며 Plan의 문서 전용 도구는 `../mcp/plan/workspace.py`에서 등록한다. `document_session.py`는 binding 재확인, 세션 lease, `worker.json` 기록과 MCP 실행·종료를 맡는다. 공유 DB gate 아래에서 이전 DB와 종료된 세션을 정리하고 `startup.create_server`를 호출한다. gate를 해제한 뒤 같은 저장소로 `Workspace`를 구성하고 문서 도구와 외부 구성 훅을 순서대로 적용한다. worker는 종료를 기록한 뒤 lease를 반납한다.
외부 연결의 인자와 작업 수명은 [beyond 연결 계약](beyond/SPEC.md#의존연결-계약)을 따른다.

공유 DB gate와 연결별 요청 직렬화 잠금은 획득을 최대 10초 기다린다. 대기 초과 호출은 operation·native 요청 생성 전 종료하며 소유자의 작업·잠금은 유지한다. 실행 제한과 cleanup·native 완료를 기다리는 시간은 이 10초와 구분한다.

Rhino 플러그인의 assembly·namespace·출력 폴더는 `AlmondRhino`, 클래스는 `RhinoPlugin`·`RhinoHost`다.
플러그인 GUID는 `39eb74f6-8283-4e43-bf26-f0106d891b75`다.
제어 pipe 접두사는 `AlmondRhino-`, worker 환경 변수 접두사는 `ALMONDRHINO_`다.
외부 세션의 바인딩에는 `attachment="beyond"`를 쓰고 Rhino 호스트 발견 정보는 `src/beyond/data/hosts`에 둔다. host 잠금은 같은 `src/beyond/data` 아래에 둔다.
실행 조회·종료 기록의 기본 위치는 각각 `src/beyond/data/execution-locators`와 `src/beyond/data/session-closes`다. 데이터 위치를 별도로 지정하면 해당 디렉터리의 두 하위 폴더를 사용한다.
RhinoTerminal의 Bridge 전송과 생명주기는 그대로 둔다. 다른 연결의 ID를 재사용하거나 잠금을 제거하지 않는다. timeout은 rollback이 아니다.

도면 레시피는 Python worker에서 읽는다. 체크아웃에서는 런처가 기존 AppData 기본 위치를 전달하거나 경로를 생략하면 [저장소 레시피](../../asset/drawing/DrawingRecipes/README.md)를 사용한다. 별도로 지정한 레시피 폴더는 우선한다.
그 밖의 일상 worker와 Bridge의 라이브러리 기본 위치는 `%LOCALAPPDATA%\Almond\<라이브러리명>`이다.
`RHINO_MCP_*_DIR`에 명시한 경로가 우선하며, RHP가 있는 저장소의 `asset/` 존재 여부로 일상 라이브러리를 바꾸지 않는다. 오프라인 개발 셸은 저장소 자산을 명시적으로 선택한다.
Bridge는 시작할 때 이 경로를 캐시하므로 worker와 실제 캐시가 다르면 native 요청을 거부한다.
기존 라이브러리를 옮기거나 캐시를 호출 중에 바꾸지 않고, 같은 설정으로 시작한 두 쪽을 비교한다.

Windows 패키지 앱의 AppData 가상화가 감지되면 `desktop_runtime.py`가 허용된 Almond 진입점만 일반 Windows 프로세스에서 다시 시작한다. 외부 직접 연결은 기존 `src/beyond/codex_host.py` 또는 `src/runtime/beyond/codex_host.py`를 사용한다. 문서 전용 MCP는 `src/runtime/mcp_server.py`를 사용한다. lease·DB·라이브러리 초기화 전에 전환하고 인증된 loopback 연결로 stdio·환경·종료 코드를 전달한다. 실제 worker의 PID와 기존 EOF 종료 절차를 유지하며, 제한된 토큰·AppContainer에서는 전환을 거부한다. stdin을 읽지 않는 라이브러리 HTTP 서버에는 중계 연결 종료를 별도 Windows 이벤트로 전달해 포트를 해제한다. 기존 AppData와 명시적 경로는 이동·병합하지 않고, 전환 실패를 빈 라이브러리로 처리하지 않는다.

설계 용어는 `Ontological_Holon`이다. 공개 도구는 `scene_05-get_holon` tool 등과 `holon_id`·`holon_ids` 계열 키를 사용하며, DB 등록 테이블은 `ontological_holons`다. 기존 ID 값과 Rhino 내부 메타데이터 형식은 유지하고 공개 응답에서 키를 변환한다. 기존 클라이언트는 새 스키마로 다시 연결해야 한다.
표현 변경을 데이터 이전이나 전체 도구 rename으로 취급하지 않는다.

## 문서 전용 Codex 실행

- **RhinoTerminal**. 저장된 `.3dm`을 열고 Rhino 명령줄에서 `RhinoTerminal On`을 실행한다. 필요하면 `PanelToggle`로 패널을 연다. PowerShell에 `almond`를 입력하거나 패널의 almond 버튼을 누르면 현재 문서용 Codex가 시작된다. Rhino 시작과 패널 복원은 터미널 실행과 별개다. 패널을 숨겨도 프로세스와 최근 출력은 유지된다.
- **이전 대화**. Codex가 열려 있다면 `/exit`로 PowerShell에 돌아온 뒤 `almond resume` 또는 패널의 resume 버튼을 쓴다. ID를 알면 `almond resume <대화 UUID>`로 직접 지정할 수 있다. 대화 목록은 Enter로 선택, Ctrl+C로 취소, Esc로 새 대화를 시작한다. 이 방법은 현재 문서의 연결·DB·작업 경로로 세션을 다시 만든다.
- **별도 창**. 저장된 `.3dm`을 `Almond 시작.cmd`에서 선택하거나 버튼 위에 끌어다 놓으면 해당 모델의 Rhino와 문서 전용 Codex가 열린다. Terminal·별도 창·beyond는 A–J 슬롯(5501–5510)을 공유한다. 기본 연결, 해제와 상태 확인은 [공통 연결 계약](#공통-구현과-유지하는-계약)을 따른다.
- **종료와 전환**. `/exit`는 Terminal의 Codex 세션을 끝낸다. `RhinoTerminal Off`와 패널의 종료·새 터미널은 셸과 자식 작업에 영향을 준다. 작업을 마친 뒤 사용한다. 다른 Rhino 문서를 열거나 Save As를 하기 전에 연결을 해제한 뒤 새 문서에 연결한다.
- **모델 이동**. 같은 폴더에서 모델 이름을 바꿔도 공유 `.almond` 위치는 같다. 폴더를 옮길 때는 공유 DB에 연결한 모든 세션을 정상 종료하고 모델과 공유 `.almond`를 함께 옮긴다. 여러 모델이 쓰는 DB는 프로젝트 단위로 관리한다. 과거 기록의 절대경로, 외부 참조, 공용 라이브러리와 Codex 대화는 이 이동으로 갱신되지 않는다.
- **남은 프로세스 확인**. `Almond 정리.cmd`는 이 설치가 소유한 프로세스만 목록에 표시한다. 기본 모드는 열린 Rhino와 Codex를 보존하고 남은 보조 프로세스를 대상으로 한다. 종료·강제 종료 모드는 대상 확인과 명시적인 입력이 필요하다. 강제 종료는 미저장 편집을 잃을 수 있다. DB·tmp·모델 파일은 정리 대상이 아니다.

프로젝트 경로는 저장된 로컬 `.3dm`을 기준으로 확인한다. `project_paths`와 `connection_paths`의 내부 `recovery=True`는 이름이 바뀌거나 삭제된 모델의 원래 절대경로로 보관 기록을 조회하는 읽기 전용 경로다. `create=True`와 함께 쓸 수 없으며 기존 경로·모델 확장자·저장소·링크 제한을 유지한다. 복구 조회는 기록의 연결·실행 identity를 확인한다. 이동한 프로젝트를 검색하거나 누락된 기록을 다시 만들지는 않는다.

전용 CLI가 이 실행에만 주입하는 MCP 서버 키는 `rhino_session`이며 일반 Codex의 전역 `rhino` 등록과 구분한다. 이전에 실행된 프로세스의 식별 호환성은 유지한다.
RhinoTerminal은 `codex.ps1 -RhinoTerminal`로 시작하며 새 대화·resume·exec에 실행별 `features.apps=false`, `features.plugins=false`를 전달한다. `mcp list`에 나타나지 않고 실행 중 추가되는 Apps와 플러그인 MCP의 등록 경로를 끈다. 일반 개인 스킬은 유지되며 플러그인 소속 스킬은 제외된다. 이 옵션은 별도 창의 전용 시작기나 일반 Codex에는 적용하지 않고, 전역·프로젝트 설정과 인증 파일도 수정하지 않는다.
[수동 CLI 검사](tests/test_terminal_launch.ps1)는 RhinoTerminal과 외부 실행기의 CheckOnly 설정을 설치된 Codex CLI로 검사한다. Rhino 관측에 대역을 사용하고 적용된 Apps·플러그인 설정과 MCP 서버 목록을 확인한다. 실제 MCP 연결과 도구 호출 검증은 [실제 Rhino 통합 검수](../../tests/README.md#실제-rhino-통합-검수)에서 수행한다.

## 일상 환경과 업데이트

일상 실행용 Python 환경은 `src/engine/.venv`에 둔다.
루트 `.venv`가 있으면 저장소 셸·`uv run`의 별도 환경으로 유지보수 대상에 포함한다. 일반 유지보수는 두 환경의 사용 여부를 모두 확인한 뒤 lock 동기화·editable 메타데이터 재설치·검증을 수행한다. 없는 루트 환경은 만들지 않는다. `-VerifyOnly`는 실행 중인 환경에서도 lock 정합성·패키지 호환성·중복·Python 버전·editable 출처/메타데이터를 읽기 전용으로 검사한다. `-Development`는 일상 환경·루트 환경·연결 등록을 변경하지 않는다. 일반 실행에서 자동 동기화하지 않는다.

일상 업데이트는 외부 연결과 작업 중인 Rhino를 정상 종료한 뒤 일상 폴더에서 `git pull --ff-only`를 실행하고 Rhino와 클라이언트를 새로 시작한다. 소스와 대응 RHP가 함께 반영된다. 최초 설치와 등록 확인은 [설치 절차](../../AGENTS.md#일상-실행과-최초-설치), 이전 등록·복구 기록의 이관은 [기존 설치 전환](beyond/SPEC.md#기존-설치-전환)을 따른다.

의존성이 바뀐 업데이트는 pull 후 클라이언트를 시작하기 전에 `./src/mcp/rebuild_environment.ps1 -VerifyOnly`로 확인한다. 실패 시 해당 환경의 MCP 클라이언트·host/worker·관리형 Rhino 연결을 정상 종료한 뒤 같은 스크립트를 `-VerifyOnly` 없이 실행한다. 환경이 사용 중이면 변경 전에 경로·PID와 함께 중단한다.

## 공유 DB와 작업자료

저장된 모델의 폴더에서 공유 DB와 임시자료를 찾는다. 연결마다 token·session·call과 프로세스 identity를 확인한다. Runtime은 `ALMOND_PROJECT_ROOT`를 설정하고 managed 도구는 프로젝트 상대경로를 적용한다.
Plan별 .almond/produced/YYMMDD_name 폴더는 재사용하며 plan_09-rename_artifact_folder tool는 현재 참조도 갱신한다.
공개 Python/C# 코드는 공식 RhinoCode를 통해 연결된 Rhino에서 실행한다. Python worker가 시작한 CLI와 Rhino 안에서 실행되는 코드를 구분한다. 호출 scratch는 `.almond/tmp/python/<token>/<operation>`이며 그 아래 `rc-<request_id 앞 12자리>`에 원본 소스·wrapper·journal·완료 receipt를 기록한다. 산출물은 선택한 Plan 폴더에 두고, 완료가 미확정인 실행 파일과 근거는 보존한다. 언어별 실행·cwd·대기 한도는 [RhinoCode 실행 계약](../mcp/script/SPEC.md)을 따른다.
로컬 조회는 scratch 폴더를 만들지 않는다. Native 요청은 Bridge 소유권 검증에 필요한 폴더를 전송 직전에 생성하고 완료 확인 후 회수한다. 결과가 불명확한 파일 쓰기는 별도 소유 기록으로 다른 연결의 쓰기·폴더 이름 변경을 차단한다. Worker 재시작이나 Plan 완료로 이 기록을 지우지 않는다.

공유 DB 파일명은 `.almond/scene.sqlite3`다. 기존 확장자 없는 `DB`의 checkpoint·close 뒤 이름을 바꾸며, 다른 worker가 사용 중이거나 두 이름·sidecar가 충돌하면 원본을 보존하고 이전을 중단한다.
호출마다 DB 사본을 만들지 않는다. 종료된 `.sessions` 정리는 프로세스·잠금·native 완료를 기준으로 하며 Plan/Step 상태와 무관하다. 고정 공유 잠금 파일은 삭제하지 않는다.

구형 `.almond/tmp/calls/<token>`에는 작업 보고서·모델·DB 백업이 섞여 있을 수 있다.
파일이 남은 구형 호출 폴더와 세션 locator는 자동 정리에서 제외한다. 기존 프로젝트를 정리할 때는 파일과 DB의 현재 자료 참조를 대조해 보존 자료를 `.almond/produced/YYMMDD_name`으로 옮기고 현재 참조도 함께 갱신한다. 당시 경로를 포함한 과거 revision과 미완료 작업 상태는 유지한다. 이전 완료 후 빈 구형 호출 폴더는 종료된 연결 정리에서 회수한다. 새 scratch와 구형 작업자료를 혼동하지 않는다.

## 확인 단계

1. **설정 확인**. Codex에서 `codex mcp get rhino --json`으로 적용된 `command`와 `args`를 읽는다. [실행별 설정](beyond/SPEC.md#한-번-설정하기)을 쓰면 같은 `-c` 인자를 검사에도 전달한다. Python은 일상 폴더의 `src/engine/.venv/Scripts/python.exe`, 호스트는 같은 폴더의 `src/runtime/beyond/codex_host.py` 또는 호환 진입점 `src/beyond/codex_host.py`를 가리켜야 한다. 이전 주소나 퇴역 등록이 남아 있으면 [기존 설치 전환](beyond/SPEC.md#기존-설치-전환)을 따른다.
2. **서버 실행**: 새 MCP 프로세스의 초기화·도구 목록을 확인한다. stdio 검사 통과는 그 서버의 증거이며 특정 대화에 도구가 전달됐다는 증거가 아니다.
3. **대화 도구 전달**: 실제 작업할 대화에서 `rhino`의 `connect_01-list_up` tool를 호출한다.
4. **실제 Rhino 작업**: 사용자가 연결한 작업 문서의 기존 형상·뷰·Layout에서 기능을 검증한다.
   기본 개발 검증은 Rhino 없이 fixture·가짜 registry·stdio 계약 검사로 수행한다. 실제 로드는 따로 보고한다.

로컬 MCP를 전달하지 않는 원격/위임 실행 환경에서는 3단계가 막힐 수 있다.
그 경우 로컬 Windows Codex 실행 환경으로 작업을 옮기거나 플랫폼의 직접 MCP 전달이 필요하다. 이 저장소의 Python 변경이나 로컬 설정 등록만으로 원격 대화의 도구 목록을 바꿀 수 없다.

실제 설치·사용 절차는 [외부 클라이언트 안내](beyond/SPEC.md#codex와-외부-mcp-클라이언트-사용)를 따른다.
