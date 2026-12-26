# 개발 검사와 검증 범위

## 변경에 맞는 검사 선택

체크아웃 루트의 PowerShell에서 실행한다. 모든 범위를 한 번씩 실행하려면 다음 명령을 쓴다.

```powershell
./tests/run_tests.ps1 -Development
```

작은 변경은 같은 명령에 `-Scope`를 붙여 영향을 받는 경계를 선택한다. 예를 들어 `./tests/run_tests.ps1 -Development -Scope Mcp`는 모델을 열지 않고 기능 호출과 저장 결과를 확인한다.

| 범위 | 실패하면 확인할 동작 |
| --- | --- |
| `Mcp` | Plan·Step 수정 후 재조회, 기존 DB 이전 중 데이터 보존, 자산 경로·무결성과 동시 저장 시 원본 보존, 구조 계산·보고서, 모델 요청의 불확실한 결과, 연결별 저장 공간과 Dashboard 조회 |
| `Beyond` | 특정 문서에 연결·종료, 중복 실행 방지, 취소·시간 초과 뒤 결과를 원래 요청에서만 조회, Python과 C# 제어 파이프 통신 |
| `Native` | [native 검사 안내](../src/bridge/tests/README.md)에 지정된 C# 동작, 3DM 재열기 후 객체·블록 표시 상태, 패널 선택, PlanSection 출력의 성공·실패 처리 |
| `Dot` | 로컬 통신 상대와 실제 Dot CLI 사이의 요청·응답·오류 처리 |
| `Integration` | 실제 stdio에서 양쪽 도구 선언과 시작 안내, 두 연결의 데이터 격리, 설치 패키지의 정책 조회, 배포 모델 GLB의 passport·삼각형 검증과 HTTP 제공 파일의 변조 거부, 런타임 배포·등록 계약 |

공개 도구가 바뀌면 해당 기능 범위와 `Integration`을 함께 실행한다. [출력 계약](../src/mcp/output_contracts.py), [공개 스키마](integration/tool_schemas.json), [런타임 선언 스냅샷](integration/tool_catalogs.md)를 실제 응답과 대조한다. Engine 변경은 [두 RHP의 빌드와 manifest 기록](../AGENTS.md#개발빌드반영)을 마친 뒤 전체 검사를 실행한다.

검사를 추가하기 전에 어떤 입력에서 사용자에게 보이는 결과가 어떻게 달라지는지 정한다. 저장과 복구는 새 연결에서 다시 읽은 값으로, 구조 계산은 독립적인 손계산으로, 공개 계약은 실제 메시지로 판정한다. 실패 시 보존해야 할 파일이나 기록도 확인한다. 동일한 고장을 기존 검사에서 재현할 수 있으면 그 사례를 사용한다.

## 공개 선언 편집과 생성

공개 도구의 이름·설명·TypeScript 입출력·입력 제약과 `## 공통 타입`은 저장소 루트의 [현행 툴 선언](../TOOL-DECLARATIONS-CURRENT.md) 한 파일에서 통합 관리한다. 기능 폴더에 별도 `tool-declarations.md`를 두지 않는다.

1. 도구를 추가·수정할 때는 [현행 툴 선언](../TOOL-DECLARATIONS-CURRENT.md)의 해당 `## 카테고리` 아래에서 `### 공개명` 블록을 편집한다. 여러 카테고리가 공유하는 별칭은 같은 문서 상단의 `## 공통 타입`에 둔다.
2. TypeScript로 표현할 수 없는 범위·패턴은 도구 블록 끝의 **입력 제약** JSON에 둔다. 키는 입력 `properties` 기준 JSON Pointer다. 예를 들어 `"/clipping_ids": {"minItems": 1}`은 빈 클리핑 목록을 거부한다. `anyOf` 순서를 고칠 때는 제약이 가리키는 분기도 확인한다. [beyond 연결 ID 규칙](../src/runtime/beyond/connection_id.schema.json)은 이 인자를 받는 모든 도구에 적용된다.
3. 아래 명령으로 [현행 툴 선언](../TOOL-DECLARATIONS-CURRENT.md)의 헤더·정렬을 검증하고 [패키지 JSON](../src/mcp/public_contract_data.json)을 생성한다. 생성기는 루트 `TOOL-DECLARATIONS-CURRENT.md`와 각 기능의 `@public_tool`, beyond의 `MANAGEMENT_TOOLS`를 대조해 입출력 계약과 실행 이름 대응표를 생성한다. 원본 누락·중복·미등록 이름은 오류다. 단독 호출의 문서 필요 여부 같은 내부 실행 정책은 해당 등록 코드에서 관리한다.
4. 공개 계약을 바꾼 경우 beyond와 RhinoTerminal의 오프라인 stdio로 두 기준 파일을 갱신한다. `Integration`은 stdio에 다시 연결해 실제 공개 결과와 대조한다.

```powershell
./src/mcp/use_offline_environment.ps1 -Development
node tests/integration/compile_tool_contracts.cjs
& $env:RHINOBEYOND_TEST_PYTHON -B -X utf8 tests/integration/render_tool_declarations.py
```

컴파일러에 `--check`를 추가하면 두 생성물의 일치 여부를 검사한다. 로컬 TypeScript 자동 탐색이 실패하면 `--typescript '<typescript.js 경로>'`를 지정한다.

## 오프라인 검사 준비

1. 이 체크아웃에서 `./src/mcp/rebuild_environment.ps1 -Development`로 `data/development/.venv`를 준비한다.
2. 전체 검사에는 .NET 8 SDK, Node.js, 로컬 Python 패키지 빌드 캐시가 필요하다. SDK 자동 탐색에 실패하면 `-DotNet '<SDK의 dotnet.exe 절대 경로>'`를 추가한다. `Mcp`와 `Dot`은 Python만으로 실행한다.
3. 실행기는 현 체크아웃의 Python·자산 경로와 오프라인 DB·임시 폴더를 설정한다. 기본 위치는 `data/offline/`, `data/t/`다. `-ScratchDirectory`로 별도 검사 폴더를 지정할 수 있다. 개별 명령을 직접 실행할 때는 별도 셸에서 `./src/mcp/use_offline_environment.ps1 -Development`로 같은 경로를 설정한다.

Native 또는 전체 검사에는 파일 검사용 NuGet 패키지 `Rhino3dm` 8.35.0이 필요하다. 처음에는 인터넷에 연결한 상태에서 아래 명령으로 검사기가 쓰는 캐시에 한 번 복원한다. 오프라인 PC에서는 마지막 명령에 `--source '<Rhino3dm.8.35.0.nupkg가 있는 폴더>'`를 추가한다.

```powershell
./src/mcp/use_offline_environment.ps1 -Development -RequireDotNet
$env:DOTNET_CLI_HOME = Join-Path $PWD 'data/dotnet-home'
& $env:RHINOBEYOND_TEST_DOTNET restore ./src/bridge/tests/AssetVisibility/AssetVisibility.csproj -p:NuGetAudit=false
```

Python 범위 안에서 한 사례를 재실행하려면 `-Scope`와 pytest 인자를 함께 준다. 예를 들어 `-Scope Mcp -TestArgs @('-k', 'cantilever')`로 외팔보 계산·보고서를 확인한다. 전체 실행에 준 `-TestArgs`는 루트 통합 검사에 적용된다. [릴리스 준비](../src/bridge/tools/prepare_release.ps1)도 같은 전체 진입점을 사용하고 각 Python 범위의 JUnit 결과를 릴리스 폴더에 기록한다.

Beyond 검사가 실패하면 실행기가 출력한 임시 폴더에서 해당 요청의 `request.json`과 완료 기록을 대조한다. 각 실행은 별도 폴더에 제어 파이프 검사 프로그램을 빌드한다.

## 별도 확인이 필요한 작업

- 설치된 Codex의 설정 해석은 [수동 CLI 검사](../src/runtime/tests/test_terminal_launch.ps1)에 `-Codex <설치한 codex.exe>`를 전달해 확인한다.
- Dashboard 화면 변경은 [브라우저 검사](../src/runtime/dashboard/README.md#개발-검사)로 좁은 창에서 필터와 이전 Loop의 Step 선택을 확인한다. 이 검사는 로컬 Chrome과 Playwright가 필요하다.
- 생성 자산의 배포 파일 전체와 출처는 `& ./data/development/.venv/Scripts/python.exe -B tests/verify_library_sources.py`로 대조한다.
- 안내 문서만 변경한 경우 링크와 명령을 확인한다. MCP 클라이언트나 배포 패키지가 실제로 읽는 문서는 소비하는 경로까지 실행한다.
- 오프라인 검사는 일회용 입력을 사용한다. 실제 모델의 형상·Undo/Redo·화면·Rhino 플러그인 로드는 아래 통합 검수에서 확인한다.

## 실제 Rhino 통합 검수

1. 통합 오케스트레이터는 사용자에게 검수할 워크트리·모델·변경 범위와 실제 Rhino 사용을 승인받는다. 문서나 DB를 바꾸는 검수는 별도 프로젝트 폴더의 복사본에서 한다. Worksession에는 필요한 파일만 붙인다.
2. 사용 중인 Rhino는 그대로 유지한다. 이미 로드된 assembly는 디스크의 새 빌드나 임시 등록 변경으로 교체되지 않는다. 기존 Rhino의 PID·시작 시각을 기록하고, 검수할 워크트리에서 `verify_runtime.py`로 소스·실행 파일의 manifest와 양쪽 Engine DLL을 확인한다. 일치하면 기존 빌드를 사용한다. 불일치하는 RHP만 대상 출력 사용 가능 여부를 확인한 뒤 다시 빌드하고 manifest를 기록·검증한다. Engine 변경은 양쪽을 빌드한다. 이전 검수 인스턴스가 로드한 assembly는 유지된다. 갱신된 RHP는 디스크 반영 후 새로 시작한 검수 인스턴스에서 확인한다.
3. 검수할 워크트리에서 `./src/bridge/tools/start_integration_rhino.ps1 -ModelPath '<시험 파일.3dm>'`을 실행한다. 스크립트는 시작 전에 시험 파일의 절대 경로를 출력하고, 기존 등록을 보존한 뒤 두 RHP 경로를 워크트리로 임시 지정해 새 Rhino를 시작한다. 이때 시작한 PID·시작 시각으로만 프로세스를 추적한다. 새 인스턴스에서 워크트리 RHP 두 개의 실제 로드 경로가 확인되면 즉시 기존 등록값을 복원하며, 시작 실패 시에도 복원을 수행한다. 이어서 같은 워크트리의 beyond에서 Rhino PID·시작 시각·시험 파일 경로가 일치하는 대상에 `ready`로 연결되는지 확인한다. 검증 연결을 해제하고 같은 PID의 RHP를 재확인한 뒤 검증 결과를 반환한다.
4. 기능 검수는 같은 워크트리에서 시작한 beyond에서 수행한다. `connect_01-list_up` tool에서 시작 스크립트가 확인한 대상의 `host_id`·PID·모델 경로를 대조하고 `connect_02-session` tool로 연결한다. 변경된 기능은 공개 도구로 검수한다. Rhino 내부 확인은 연결된 시험 문서에서 `script_02-run_rhino` tool을 사용한다. 결과를 기록하고 시험 연결과 식별한 검수용 Rhino만 정상 종료한 뒤 일상 경로에서 `install_runtime.ps1 -VerifyOnly`로 등록을 확인한다. 사용자의 기존 Rhino에는 연결·종료·문서 변경을 수행하지 않는다.

시작기는 기존 독립 Rhino launcher로 상위 Windows Job에서 분리한 프로세스만 실행한다. 상위 Job 안에서 `launch_integration_rhino.py`를 실행할 때는 `desktop_runtime.py` 중계를 통해 일반 데스크톱 세션에서 분리 실행을 확인한다. 원래 등록값과 형식은 `data/runtime-integration/<id>/registration.json`, 새 PID·시작 시각·모델·RHP 경로는 같은 폴더의 `process.json`에 남긴다. 원복 실패 시에도 이 근거로 검수 인스턴스만 재식별한다.

사용자와 일상 체크아웃에서 특정 커밋을 검수하기로 합의했다면 기존 HEAD·브랜치를 기록하고 깨끗한 상태에서 `git switch --detach <SHA>`로 이동한 뒤 같은 절차를 따른다. 끝나면 합의한 HEAD와 브랜치로 되돌린다. 전원이 끊기는 등 시작 스크립트의 복구가 완료되지 않았다면 저장된 등록 백업과 현재 값을 대조해 원래 경로를 복원한다. 검수 중 다른 작업이 바꾼 등록은 덮어쓰지 않고 차이를 보고한다.

### Worksession 종료 확인

Worksession 검수는 별도 시험 파일에서 하거나 같은 모델의 마지막 검사로 배치한다. 종료를 확인할 때까지 해당 시험 인스턴스는 재사용하지 않는다. 시험 대상과 분리된 다른 작업은 계속할 수 있다.

1. `connect_05-close_session` tool이 `unconfirmed`를 반환하면 먼저 같은 `connection_id`와 `request_id`로 결과를 조회한다. 새 종료 요청은 보내지 않는다. `unconfirmed`만으로 팝업이 떴거나 Rhino가 닫혔다고 판단하지 않는다. `save_request_id`가 있으면 `script_03-get_execution` tool로 저장 결과를 확인한다.
2. 종료 결과가 여전히 미확정이면 시작 기록의 PID·시작 시각과 일치하는 시험 창에서 `Save worksession changes?` 팝업을 확인한다. 폐기가 승인된 시험 Worksession이고 클릭 권한도 있을 때만 GUI 도구 또는 Windows UI Automation으로 그 팝업의 **아니요**를 누른다. 클릭 권한이 없거나 승인이 거부·시간 초과되면 식별한 시험 창과 팝업을 알려 수동 처리를 요청한다. 승인 우회나 강제 종료는 하지 않는다.
3. 팝업 처리 후 같은 두 ID로 결과를 다시 조회하고, 기록한 PID·시작 시각의 프로세스가 끝났는지 확인한다. 결과가 `completed`이고 대상 프로세스 종료가 확인된 경우에만 종료 검사를 통과로 기록한다.

## 작업 워크트리와 squash 검증

위임 직전에 새 티켓 워크트리의 `HEAD`를 오케스트레이터가 정한 통합 커밋의 전체 SHA와 대조한다. 검사가 통과하면 위임한다.

```powershell
./tests/verify_integration_worktree.ps1 -TicketWorktree '<티켓 워크트리>' -ExpectedBase '<통합 커밋 전체 SHA>'
```

다음 검사는 일상 `main`에 squash를 반영하는 경우에만 사용한다. 상위 gitlink에 고정한 일상 폴더에서는 브랜치를 전환하지 않고 HEAD와 gitlink, 추적 파일 상태를 대조한다.

일상 폴더에 `main`을 체크아웃한 뒤, 원본 작업 브랜치나 커밋 참조를 삭제하기 전에 검사한다. `-ExpectedBase`는 squash 직전 `main`의 전체 SHA, `-SourceCommit`은 squash한 작업의 전체 SHA다. 검사기는 `main`의 부모 하나, 원본과 동일한 파일 트리, 일상 폴더의 `main` 체크아웃과 추적 파일 상태를 검증한다.

```powershell
./tests/verify_integration_worktree.ps1 -ExpectedBase '<이전 main 전체 SHA>' -SourceCommit '<작업 커밋 전체 SHA>'
```

## 결과 보고 기준

| 확인한 단계 | 확보한 증거 |
| --- | --- |
| 오프라인 검사 | 실행한 모듈·계약·fixture에서 어떤 검사가 통과하거나 실패했는지. 현재 [native 검사 범위](../src/bridge/tests/README.md)와 [Undo·관측 검사 상태](../src/bridge/RhinoBeyondBridge/tests/script_executor_undo/README.md)도 확인한다. |
| RHP 빌드와 출력 검증 | 빌드한 구성요소, 생성·배치된 파일, `verify_runtime.py`로 확인한 소스·배포 파일의 manifest 정합성. 전체 검증은 양쪽 Engine DLL의 바이트 일치도 확인한다. `--record`는 manifest를 갱신하고 기본 호출은 기록을 대조한다. |
| Rhino 등록 | 일상 체크아웃에서 `./src/rhp/tools/install_runtime.ps1 -VerifyOnly`로 확인한 등록 파일 경로, 로드 모드와 연결 명령 캐시. |
| 실제 플러그인 로드 | 허가된 통합 검수에서 Rhino PID, 로드된 플러그인과 실제 assembly 경로. |
| Rhino에서만 확인 가능한 동작 | 통합 검수에서 확인한 모델링·뷰·Layout·UI 동작과 재현 조건. 실행하지 못한 항목을 명시한다. |

실행한 단계와 확인 범위를 근거와 함께 보고한다. 실패나 실행할 수 없었던 검사, 현재 자동 검사가 다루지 않는 동작도 명시한다.
