# RhinoBeyond 개인 포크

## 작업 원칙

- Rhino API 동작이나 구현 방법을 확인할 필요가 있으면 [McNeel 공식 개발자 사이트](https://developer.rhino3d.com/)에서 [RhinoCommon API](https://developer.rhino3d.com/api/rhinocommon/)와 관련 Rhino API 문서·예제를 검색하고, 적용 버전·제약을 확인해 구현과 검증에 활용한다. 한 API 경로에서 재현한 한계를 Rhino 전체의 제약으로 단정하지 않는다.
- 사용자는 개발자가 아니다. 실제 사용할 때까지의 절차를 생략하지 말고, 바꾼 파일과 결과를 구체적으로 설명한다.
- 개발 워크트리, GitHub main, 일상 폴더, 디스크의 RHP·의존 파일, Rhino 등록, 실행 중 로드된 assembly를 구분한다. 소스 수정은 설정 변경이라고 축소하지 않는다.
- 빌드 성공·파일 배치·등록·실제 로드·모델링 검증은 각각 별도 증거다. 구현과 현재 상태를 확인하지 않고 재빌드·재시작을 단정하지 않는다.
- 기존 사용자 변경·모델·DB를 보존한다. Rhino를 강제 종료하지 않는다. Rhino 실행이나 RHP 로드 사실만으로 빌드·일상 폴더 갱신을 중단하거나 종료를 요구하지 않는다. 이미 로드한 assembly는 해당 프로세스에서 유지된다. 디스크 교체 후 새로 시작한 Rhino는 등록 경로에서 갱신된 파일을 로드한다.
- 개발 검사와 티켓별 검증은 오프라인으로 수행한다. 여러 개발 결과를 통합하는 오케스트레이터는 사용자와 대상·변경 범위를 협의하고 명시적으로 허가받은 경우에만 [실제 Rhino 통합 검수](tests/README.md#실제-rhino-통합-검수)를 수행한다.
- 설정 완료 후 답변하라는 요청에는 일상적인 설명을 줄이고, 중요한 차단과 직접 질문에만 즉시 답한다.
- 태스크는 세션을 기준으로 관리한다. 같은 세션에서 이어지는 작업은 기존 태스크의 범위·진행 내용·결정·검증 근거를 갱신하며 이어가고, 별도 후속 태스크로 분리해 진행 맥락을 끊지 않는다.
- 세션에 위임할 때 질문은 질문 도구 대신 메시지로 하도록 전달한다. 질문과 각 선택지에 각각 번호를 붙이고, 답이 필요한 이유와 작업에 미치는 영향을 함께 설명한다.
- 티켓 위임 직전과 일상 `main`의 squash 반영 후에는 [작업 워크트리와 squash 검증](tests/README.md#작업-워크트리와-squash-검증)의 검사기를 실행한다.
- 사용 세션에서 `script_02-run_rhino` tool로 반복 실행된 원시 코드 패턴을 검토해, 재사용 가능한 패턴은 지침·프롬프트에 상용구로 남기지 않고 검증된 내장 C# `script_preset`(`src/mcp/script/presets/` 및 `src/mcp/script/presets/INDEX.md`)으로 승격한다.

## Agent skills

### Issue tracker

이슈와 Wayfinder는 개인 포크의 GitHub Issues를 사용한다. [이슈 운영](docs/agents/issue-tracker.md)

### Triage labels

이슈 분류에는 기본 다섯 라벨을 사용한다. [라벨 기준](docs/agents/triage-labels.md)

### Domain docs

도메인 용어와 결정 기록은 저장소 루트에서 관리한다. [도메인 문서](docs/agents/domain.md)

## 구조와 변경 경계

이름과 실행 경로는 [GLOSSARY.md](GLOSSARY.md)와 [연결 경로 안내](src/runtime/CONNECTION-SPEC.md)를 따른다. 구조는 [SPEC.md](SPEC.md), 기능별 사용법은 [README.md](README.md)의 링크를 필요할 때 읽는다.

- `src/mcp`: 기능별 도구·선언·계산·라이브러리와 단독 CLI.
- `src/jev`: OpenGateway 기반 독립 검수 도구. 최근 사례만으로 검수 범위를 단정하지 않고, [Jev 개발 원칙](src/jev/AGENTS.md)에 따라 작은 실험으로 검증하면서 기능을 하나씩 추가한다.
- `src/runtime`: 문서 선택·시작·종료, 공유 저장소·실행기, beyond·Dot·RhinoTerminal. 외부 연결기는 문서 실행기의 공개 확장 훅을 사용한다.
- `src/bridge`: 공유 Engine, Bridge·RhinoBeyond 진입점과 빌드, 패널 웹 원본. Bridge는 MCP의 기능별 native 코드와 RhinoTerminal도 컴파일한다.
- 기존 클라이언트·버튼·RHP 고정 출력·일상 Python 환경의 주소와 전환 조건은 [호환 목록](SPEC.md#기존-설치와-공개-진입점)에 둔다.
- 모듈 전용 테스트는 각 모듈의 `tests/`, 여러 모듈의 계약 검사는 루트 `tests/`에 둔다. 의존 방향·변경 범위는 [소유권과 의존 방향](SPEC.md#소유권과-의존-방향)를 따른다.

두 RHP의 assembly는 `RhinoBeyondBridge`와 `RhinoBeyond`, 공용 엔진은 `RhinoBeyond.Engine`이다. 플러그인·패널 GUID와 공개 도구 schema·Undo/Redo 계약을 보존한다. 경로 정리 때문에 기능을 리팩터링하지 않는다. Engine DLL을 Bridge RHP나 상위 리포의 `mcp/native`와 혼동하지 말고 설치된 패키지를 패치하지 않는다.
이 저장소는 상위 Rhino 리포의 `mcp/RhinoBeyond` 서브모듈이다. 이 리포의 commit/push 이후 상위 gitlink를 갱신하며, 상위의 다른 작업과 섞지 않는다. 개인 통합 검토는 `Refactoring`, upstream `codex/undo-recovery`는 기존 `release/0.7.0rc2` Undo 수정 범위를 유지한다.

## 일상 실행과 최초 설치

일상 폴더는 브랜치 이름과 무관하게 `C:\TOOL\Rhino\mcp\RhinoBeyond`다. 평소 Rhino의 Bridge/RhinoBeyond 등록과 beyond command/args를 이곳에 고정한다. 통합 검수에서 사용자가 워크트리 런타임 직접 등록을 허가하면 [검수 절차](tests/README.md#실제-rhino-통합-검수)의 임시 등록·복구를 따른다. 사용 중인 Rhino는 기존에 로드한 assembly를 계속 사용하므로 유지한다. 검수용 새 PID·시작 시각으로 워크트리 RHP 로드를 확인하면 기존 등록을 즉시 원복하고 시험 모델의 연결을 검증한다. 종료와 기능 검사는 식별한 검수 인스턴스만 대상으로 한다.

최초 설치에는 해당 환경의 host/worker와 Rhino 연결을 종료한 뒤 리포 루트에서 실행한다.

```powershell
./src/mcp/rebuild_environment.ps1
./src/rhp/tools/install_runtime.ps1
```

첫 명령은 `src/engine/.venv`에 Python 3.12.12·`uv.lock` 의존성과 editable MCP를 구성한다. 둘째는 기존 등록을 `data/runtime-install`에 백업하고 다음 고정 파일을 등록한다. 예전 `src/engine/rebuild_environment.ps1`은 첫 명령에 전달한다. 외부 Codex를 사용할 때만 [beyond의 외부 클라이언트 설정](src/runtime/beyond/SPEC.md#한-번-설정하기)를 추가로 따른다.

| 플러그인 | 등록 파일 | GUID |
|---|---|---|
| Bridge | `src/rhp/RhinoBeyondBridge/plugin-runtime/RhinoBeyondBridge.rhp` | `c337dbb8-394a-4593-9c2b-a3d7cfc91893` |
| RhinoBeyond | `src/rhp/RhinoBeyond/plugin-runtime/RhinoBeyond.rhp` | `39eb74f6-8283-4e43-bf26-f0106d891b75` |

등록 확인은 `./src/rhp/tools/install_runtime.ps1 -VerifyOnly`다. RHP 경로, 현행 연결 명령, 폐기된 연결 명령의 잔존 여부를 검사한다. 갱신이 필요하면 Rhino를 닫고 이 스크립트를 `-VerifyOnly` 없이 실행한다. 기존 등록을 백업한 뒤 폐기된 연결 명령을 제거한다. 실제 로드 경로 확인은 사용자가 별도로 요청한 경우 새 Rhino에서 수행하며, 등록 검증과 구분한다. 예전 standalone Terminal GUID `27D4B9A1-8FAD-421C-B64A-7A213D3B4079`가 남았다면 백업 후 중복 등록을 제거한다.

Codex에 이전 연결 주소나 중복 등록이 남았거나 기존 실행·종료 기록을 새 위치로 옮겨야 하면 [일회성 전환 절차](src/runtime/beyond/SPEC.md#기존-설치-전환)를 따른다.

[일상 업데이트와 Python 환경 확인](src/runtime/CONNECTION-SPEC.md#일상-환경과-업데이트), [RhinoTerminal·별도 창 사용](src/runtime/CONNECTION-SPEC.md#문서-전용-codex-실행)과 [beyond 사용](src/runtime/beyond/SPEC.md#매번-사용하기)을 따른다.

패널 명령은 `Beyond`, `BeyondLibrary`, `BeyondStructure`, `BeyondResults`다. 브라우저는 `BeyondLibraryBrowser`, 프로젝트 현황은 `BeyondDashboard`, 연결 해제는 `BeyondDisconnect`를 사용한다. 패널이 숨으면 Terminal/Layers와 같은 dock에 둔다.

## 개발·빌드·반영

기존 적합한 워크트리를 우선 사용한다. 새 작업은 최신 통합 기준에서 분기하고 환경은 각 체크아웃에서 새로 구성한다. venv를 복사·공유하지 않는다. 작업 폴더를 바꾸는 것만으로 모델 DB·슬롯·로드된 RHP가 격리되지는 않는다.

일반 시작은 의존성을 동기화하지 않는다. Python 공통 도구 변경 후에는 관련 beyond MCP 또는 Terminal에서 실행한 CLI 세션을 정상 종료하고 새로 시작한다. 시작 시 현재 등록과 생성된 공개 schema로 카탈로그를 구성한다. `uv.lock` 버전·세션 source fingerprint·실제 worker schema 검사를 유지한다. 기존 프로세스에 대한 hot reload/restart 도구는 제공하지 않는다.

Rhino 실행 여부와 관계없이 개발 워크트리에서 RHP를 빌드할 수 있다. 빌드 스크립트는 대상 출력 파일의 사용 가능 여부를 확인하고 staging 후 교체한다. 파일 잠금으로 교체가 막히면 기존 파일을 보존하고 실제로 막힌 경로와 단계를 확인한다. 빌드와 디스크 반영, 새 Rhino의 실제 로드 확인을 구분한다. .NET 8 SDK와 Windows Rhino 8 SDK를 사용하며 Rhino SDK는 설치된 버전을 참조한다. .NET은 `src/rhp/RhinoTerminal/data/sdk/dotnet.exe`가 있으면 우선 사용하고 없으면 설치된 SDK를 확인한다.

```powershell
./src/bridge/build.ps1
./src/bridge/RhinoBeyond/build.ps1
& ./src/engine/.venv/Scripts/python.exe -B src/bridge/tools/verify_runtime.py --record
& ./src/engine/.venv/Scripts/python.exe -B src/bridge/tools/verify_runtime.py
```

Bridge와 RhinoBeyond 출력은 위의 각 `plugin-runtime` 폴더다. Engine을 변경했다면 양쪽을 빌드해 `RhinoBeyond.Engine.dll`이 같게 한다. RHP와 의존 DLL·deps/runtimeconfig JSON·archive를 함께 추적한다. Rhino 제공 DLL은 포함하지 않는다. 빌드는 staging 후 교체하며 등록하지 않는다. Terminal과 RhinoBeyond는 이 고정 출력 위치에서 `src/runtime`을 찾으므로 출력 깊이를 유지한다.

검증 기록은 `src/bridge/RhinoBeyondBridge/runtime-manifest.json`과 `src/bridge/RhinoBeyond/runtime-manifest.json`으로 나뉜다. 모듈별 빌드 후에는 `verify_runtime.py --record --component bridge` 또는 `--component beyond`로 자기 기록만 갱신한다. 통합 시 옵션 없이 검사하면 양쪽 기록과 Engine 바이너리 일치까지 확인한다.

**개발 워크트리에서 구현·빌드·검증 → 소스와 실행 파일을 같은 commit → push·PR·merge → 상위 gitlink 갱신 및 일상 폴더에 검증한 버전 반영 → 새 Rhino 시작 시 갱신된 런타임 로드**가 전체 전달 순서다. 실제 로드 검증은 별도 요청이 있을 때 수행한다. 사용자에게 빌드·바이너리 복사·등록 수정을 떠넘기는 소스만의 전달은 하지 않는다. commit, push, merge, 일상 파일 갱신과 실제 로드를 각각 구분해 보고한다.

## 데이터와 실행 안전

기존 AppData 라이브러리와 명시적 `RHINO_MCP_*_DIR`을 보존한다. 저장소 `asset/`, wheel의 `rhinobeyond/data/`, AppData의 이름은 서로 다른 배치다. Bridge와 Python의 라이브러리 경로를 일치시키고 원본 다운로드 URL·manifest 상대 경로·모델 바이트·해시를 임의로 바꾸지 않는다. 자산 준비·등록·갱신의 잠금 범위는 [자산 스펙](src/mcp/asset/SPEC.md)을 따른다.

[공유 DB와 작업자료](src/runtime/CONNECTION-SPEC.md#공유-db와-작업자료)의 잠금·회수·이전 규칙을 따른다. 모델을 이동하거나 이름을 바꾸기 전에 연결을 정상 종료한다. 기존 프로젝트 DB의 스키마 정합(DB align)이 필요할 때는 런타임에 자동 마이그레이션 코드를 추가하지 않고, 백업을 만든 뒤 에이전트가 대상 DB 스키마를 직접 정렬하고 무결성(`PRAGMA integrity_check`, `PRAGMA foreign_key_check`)을 검증한다.

프로젝트 정보는 `context_04-get_project_info` tool에서 필요한 `option`만 고른다. 파일 작성에는 `plan_03-set_working` tool이 반환한 회차 산출물 폴더와 프로젝트 상대경로를 사용한다. 고정 조회와 수정 실행의 경계는 [Inspect](src/mcp/inspect/SPEC.md), [Capture](src/mcp/capture/SPEC.md), [Bridge](src/bridge/SPEC.md#문서-변경과-비동기-결과)를 따른다. 결과가 미확정인 수정을 자동으로 재시도하지 않는다.

임시 개발 자료는 ignored `data/`에 두고 모델 데이터와 섞지 않는다. SPEC·AGENTS에는 현재 구조·계약·작업 규칙만 유지한다. 과거 설계안·진행 보고·커밋별 변경 내역·검증 실측은 누적하지 않는다. 사용자 모델·DB 삭제는 명시 요청이 있을 때만 한다.

공개 도구명은 `<category>_<NN>-<name>`을 사용하며 기존 이름의 별칭은 등록하지 않는다. DESCRIPTION·입력 설명·후속 안내에서 등록된 도구를 언급할 때는 `<공개 도구명> tool`로 표기한다. Python 함수명·native command·DB 식별자는 공개 호출명과 구분한다.

공개 MCP 도구의 응답은 구조화된 객체로 반환한다. 성공한 읽기 조회에는 공통 `status`를 두지 않는다. 작업 상태를 전달할 때 완료 성공은 `status: "executed"`로 표기한다. 실패는 고정된 `error_code`와 읽기 쉬운 `message`를 반환한다. 후속 행동이 필요하면 `next_step_guide`에 방법을 적는다.

공개 도구의 설명·인자·응답을 바꿀 때는 루트 [`TOOL-DECLARATIONS-CURRENT.md`](TOOL-DECLARATIONS-CURRENT.md)와 실행 함수를 함께 수정한다. 기능별 폴더에 `tool-declarations.md`를 분산해 두지 않는다. [편집·생성 절차](tests/README.md#공개-선언-편집과-생성)에 따라 패키지 계약을 생성하고 실제 stdio 응답과 대조한다. 코드 기반 예시와 실제 Rhino 검증 결과를 구분한다.

단독 71개, 문서 전용 78개, beyond 83개를 이름과 schema로 대조한다. 커밋 전 현재 체크아웃에서 beyond·RhinoTerminal의 `initialize`와 `tools/list`를 수집한다. 공통 시작 안내와 도구 목록·설명·입출력 스키마를 확인하고 [런타임 선언 스냅샷](tests/integration/tool_catalogs.md)과 [공통 스키마 기준](tests/integration/tool_schemas.json)을 같은 변경에 반영한다.

## 검증

- 전체 오프라인 검사는 `./tests/run_tests.ps1 -Development`로 실행한다. 변경한 영역만 볼 때는 [검사 범위](tests/README.md#변경에-맞는-검사-선택)에서 `-Scope`를 고른다. 회귀 검사는 입력과 관찰 가능한 결과를 연결한다. 같은 실패를 이미 잡는 검사, 내부 호출 순서와 폐기된 코드의 부재만 확인하는 검사는 추가하지 않는다.
- 변경에 맞는 검사·명령·판정 기준은 [개발 검사 안내](tests/README.md)에서 고른다. 개발 검사는 Rhino와 일상 MCP 호스트를 실행하거나 종료할 필요 없이 수행할 수 있게 유지한다. 체크아웃별 개발 환경을 사용해 일상 venv·호스트·연결 등록을 보존한다. 실행 중 호스트의 소스까지 보호해야 하면 별도 워크트리를 사용한다.
- C# 오프라인 fixture와 RHP 빌드는 Rhino가 열린 상태에서도 수행할 수 있다. 출력 위치와 교체 절차는 [개발·빌드·반영](#개발빌드반영)을 따른다.
- Rhino에서만 확인할 수 있는 동작은 개발 검사 범위 밖이다. 통합 오케스트레이터가 허가받아 검수한 경우 실제 Rhino 결과를 별도로 보고한다. 오프라인 fixture에는 전용 입력을 사용한다.
- 검사별 결과와 실제 확인 범위를 기록한다. 기존 실패와 환경 제약을 보고하고 검증 기준을 보존한다.
