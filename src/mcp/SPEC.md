# MCP 계약

이 모듈은 공개 MCP 도구, 계산·자산 API, 단독 CLI를 소유한다.
작업 규칙은 [루트 AGENTS.md](../../AGENTS.md), 공통 경계는 [루트 SPEC](../../SPEC.md)를 따른다.

## 구성과 의존 관계

- `./`: Python package의 소스와 공개 도구·계산·라이브러리 API.
- [Runtime](../runtime/CONNECTION-SPEC.md): 문서 시작·재연결, 공유 저장소와 native 완료 확인.
- `release_validation/`: Python 패키지 배포 검증.
- `tests/`, `pytest.ini`, `run_tests.ps1`: 모듈 검사. beyond import 없이 실행한다.
- `rebuild_environment.ps1`: 일상 환경과 이미 존재하는 루트 환경을 함께 정합화한다. `-VerifyOnly`는 패키지를 변경하지 않고 검사하며, `-Development`는 개발 환경만 대상으로 한다.
- `use_offline_environment.ps1`: 현재 셸과 자식에만 로컬 검사 경로를 설정한다.

beyond는 runtime의 binding 검증·구성 훅을 사용한다. MCP는 beyond 구현을 참조하지 않는다.
Python package 이름은 `rhinobeyond`이며 CLI는 `rhinobeyond` 하나를 제공하고 도구 schema를 보존한다.
소스는 이 폴더에 직접 둔다. editable 설치는 `rhinobeyond.py`가 이곳의 `__init__.py`를 package로 로드하며, wheel은 빌드 경로 매핑으로 `rhinobeyond/`에 담는다.
이 진입 파일은 wheel에 포함하지 않는다.
runtime 메타데이터 도구는 `context_04-get_project_info` tool, beyond 내부 완료 조회는 `worker_state`다.
공개 도구 이름에 제품·클라이언트 접두사를 붙이거나 이전 이름의 alias를 남기지 않는다.
각 기능의 `native/`에 있는 C# 도구 구현과 `rhino`의 공통 모델링 코드·재료 정책은 MCP 소유지만 Bridge에 컴파일되므로, 변경 시 Bridge 빌드가 필요하다. Python package가 사용하는 웹 원본은 [RHP Asset Panel](../bridge/SPEC.md)의 공유 자원이다.

공개 API 동작이나 스키마를 바꾸면 루트 통합 검사를 수행한다. beyond의 새 stdio host는 현재 체크아웃의 등록 목록과 생성된 공개 스키마를 읽어 카탈로그를 구성한다. 실행 중인 세션은 시작 시 소스 fingerprint를 유지하므로 변경 후 정상 종료하고 새로 시작한다.

공통 오류 반환 필드인 `status`, `message`, 선택적 `error_code`는 `tool_response.py`에서 구성한다. 각 도구의 JSON 문자열·dict·이미지 반환 방식과 변경 적용·정합 필요 상태는 각 호출부가 유지하며, 공통 오류 필드만으로 rollback 여부를 추정하지 않는다.

공개 응답은 선언된 필드로 제한한다. `tool_response.transform_response`는 구조화 본문과 FastMCP의 문자열 `result`를 구분하며, 본문 안의 사용자 JSON과 이미지·오류 플래그를 보존한다. 같은 본문을 나타내는 text와 structured content에는 같은 변환 결과를 적용한다.

공개 응답의 필드 투영은 열린 JSON인 metadata `policy`, RhinoCode `version`, 스크립트 `result` 내부의 키를 유지한다. `context_04-get_project_info` tool은 실패한 개별 관찰에 null이나 경고를 반환할 수 있다. 문서 관찰 오류의 원인은 `message`에서 확인한다.

## 기능별 구현과 소유권

### 로컬 DB Dashboard

사용법과 DB 접근 범위는 [Dashboard 읽기 계약](../runtime/dashboard/README.md#읽기-계약)을 따른다.

### 기능별 Python 모듈

도면 구현은 [drawing](drawing/SPEC.md), 다이어그램 조회·배치는 [diagram](diagram/SPEC.md)에 있다. 프로젝트·정책은 `context/`, 설계 조사는 `research/`에서 등록한다. 구조·피난은 `analysis/`에 있다. 나머지 기능의 등록 원본은 `registration.py`의 `FEATURE_MODULES`에서 찾는다.
배포 검증은 `release_validation/`에 둔다.
자산 생성·변환·출처 기록은 `asset/generation/`, 구조해석 검증은 `analysis/validation/`, 시공 기준 문서 생성은 `research/`가 소유한다.
이 개발 스크립트들은 공개 MCP 도구 등록 코드와 구분한다.
인자 없는 `rhinobeyond`와 `rhinobeyond serve`는 문서 연결 없이 공용 도구 71개와 자산 리소스를 제공한다. 정책·라이브러리·저장 자료 조회와 로컬 계산은 그대로 실행한다. Rhino가 필요한 분기에서는 전송·변경 전에 문서 연결 방법을 안내한다. 저장된 문서에서 `RhinoTerminal On` 후 `codex` 또는 `agy`를 실행해 연결하거나, 열린 Rhino의 저장 문서를 beyond(`connect_01-list_up` → `connect_02-session`)에서 선택한다.
`rhinobeyond doctor`는 라이브러리 경로·manifest·상태 DB 위치의 쓰기 가능 여부를 검사해 성공 0, 실패 1을 반환한다. 플러그인 등록은 `src/rhp/tools/install_runtime.ps1 -VerifyOnly`로 확인한다.

각 기능의 `register(mcp, context)`는 명시적으로 도구·resource를 등록한다. `startup.create_server`는 전달받은 경로·전송 함수로 서비스와 기능을 조립하고 `ServerApplication`을 반환한다. `server.py`와 CLI는 이 생성 경계를 호출하는 진입점이다. 모듈 import만으로 DB·라이브러리를 초기화하지 않는다.
폴더명을 입력받아 SQL이나 모듈을 동적으로 찾거나 실행하지 않는다.

| 폴더 | 분류·성격 | 소유한 구현과 기능 |
|---|---|---|
| [`context`](context/SPEC.md) | 프로젝트·정책 | 선택한 프로젝트와 문서, 파일 카탈로그, Worksession, 현재 작업 및 정책을 조회한다. |
| [`inspect`](inspect/SPEC.md) | 관찰 | 문서·화면 상태, 객체 속성과 형상, 중첩 블록을 조회한다. |
| [`plan`](plan/SPEC.md) | 작업계획 | `plan_02-create` tool, `plan_05-get` tool, `plan_08-list` tool, `plan_12-update` tool, `plan_07-list_revisions` tool |
| [`scene`](scene/SPEC.md) | Scene·Holon | Scene·객체 연결, Holon의 독립 등록·계층·의미 공유·동기화·포커스와 SQLite·3DM 기록을 관리한다. |
| [`research`](research/SPEC.md) | 설계 참고자료 | 시공 지침·유형 서사·상세자료 후보 탐색과 ConstructionLibrary·HistoryLibrary를 소유한다. |
| [`intersect`](intersect/SPEC.md) | 교차 탐색·해결 | 형상 교차와 중복을 판정하고, 선택한 쌍의 절삭·삭제 결과를 검증한다. |
| [`model`](model/SPEC.md) | 모델 편집 | 재료 조회·배정과 평면 면 편집을 소유한다. |
| [`script`](script/SPEC.md) | 실행·저장 | 공개 RhinoCode 실행·결과 표시와 연결 문서의 저장을 소유한다. |
| [`grasshopper`](grasshopper/SPEC.md) | Grasshopper | 라이브러리·캡슐 조회와 네이티브 정의 실행을 소유한다. |
| [`asset`](asset/SPEC.md) | 자산 | 자산 탐색·등록·배치·파생 도면·repository, 공개 resource와 비공개 generated-asset helper, 자산 색인 SQL을 소유한다. |
| [`diagram`](diagram/SPEC.md) | 다이어그램 | 사람·나무·기호 등 벡터/CAD 자산의 조회·검색·배치를 소유한다. 자산 DB·manifest indexer·블록 배치 실행기를 공유한다. |
| [`drawing`](drawing/SPEC.md) | 도면 | 레시피·스타일·해치·PlanSection과 이전 Sheet 기록의 보존을 소유한다. |
| [`analysis`](analysis/SPEC.md) | 구조검토 | 설계 기준·구조검사·시각화·보고서, 관련 계산·하중·study 모듈과 검사 이력 SQL을 소유한다. |
| [`analysis/egress`](analysis/SPEC.md) | 피난검사 | 피난 조건 검사를 소유하고 공용 시공 라이브러리 데이터를 사용한다. |
| [`exchange`](asset/exchange.py) | 외부교환 | 생성 자산의 기존 GLB·`.almond.json` 판독과 새 `.rhinobeyond.json` 계약, 재료·metadata 복원·배치·실측 비교와 내부 helper를 소유한다. 공개 MCP 도구는 등록하지 않는다. |
| [`capture`](capture/SPEC.md) | 캡처·뷰 조작 | 뷰·Layout·검사 타일의 PNG와 모델 뷰의 회전·줌을 소유한다. |
| [`judge`](judge/SPEC.md) | 사전 검수·판독 | 제출 PDF·피드백 마크업·뷰포트 배지·평면 구역·완료 주장의 로컬 결정론적 계측과 OpenGateway Decisions 판독 도구를 소유한다. |

### 공개 도구 위치

공개 호출명은 `<category>_<NN>-<name>`이다. 기능의 `@public_tool(mcp, 공개명, standalone=…)`에 실행 이름과 단독 정책을 둔다. 문서 전용 등록은 `../runtime/mcp_server.py`와 해당 기능이, 외부 연결 관리 이름은 `../runtime/beyond/beyond_host.py`의 `MANAGEMENT_TOOLS`가 소유한다. `public_names.py`는 생성 패키지의 실행 이름 대응표를 읽는다.

공개 설명·스키마는 루트 [현행 툴 선언](../../TOOL-DECLARATIONS-CURRENT.md) 한 파일에서 편집하고 [편집·생성 절차](../../tests/README.md#공개-선언-편집과-생성)에 따라 컴파일과 실제 stdio에서 대조한다.

### 공용 서비스와 DB 연결

- `feature_context.FeatureContext`는 한 서버가 소유하는 store·라이브러리·전송 함수·선택적 RhinoCode 실행 함수와 보고서 경로 제공자를 명시한다. 전체 모듈 namespace를 노출하거나 호출 중 전역 서비스를 교체하지 않는다. 기능은 전달받은 의존성만 사용한다.
- `startup.py`는 명시적 시작 시점에 경로·라이브러리 인스턴스·색인 동기화·MCP를 조립한다. `bridge_transport.BridgeTransport`는 전달받은 endpoint에 기존 TCP framing을 적용한다. `asset/library_index.py`의 `AssetLibraryIndexer`는 drawing·diagram·generated manifest가 공유한다. `paths.py`, `asset/asset_passport.py`와 native 모델링 자원도 공용이다.
- `retrieval_store.RhinoBeyondStore`는 8개 feature store를 정적으로 합성하고 공용 Scene revision을 기록한다. `store_database.StoreDatabase`는 전달받은 DB 경로의 작업별 SQLite 연결, commit·rollback·close, 기초 스키마와 마이그레이션 순서를 담당한다. 초기 DDL에서 최종 FK 검사까지 한 쓰기 트랜잭션을 사용한다. `RhinoBeyondStore._connect`는 기능 저장소 호출을 이 연결로 전달하고, `store_common.py`는 직렬화·시각·공용 예외 identity를 제공한다.
- `asset`, `grasshopper`, `scenes`, `components`, `plan`, `drawing`, `analysis`의 `store.py`가 각각 기능의 규칙과 SQL을 소유한다. DB를 기능별로 새로 만들거나 일반 UPSERT 엔진으로 바꾸지 않는다. 한 논리 작업의 검사와 기록은 이전과 같은 연결·transaction에서 실행된다.
- `plan`은 Component reader를 사용한다. `drawing`의 기존 Sheet 연결 자료는 보존하되 Component·Scene 해제를 막는 제약은 제거한다. `scenes`도 component의 객체 소유·관측 helper를 사용한다. 이 호출들은 같은 facade의 명시적 메서드이며 폴더를 파싱하지 않는다.
- Component는 DB 사전검사 → native 변경 → 완전한 snapshot 확인 → DB 기록의 기존 순서를 지킨다. native 실행 후 DB 오류를 Rhino rollback으로 취급하지 않는다.
- bound runtime은 StoreGate 안에서 같은 서버 생성 함수를 호출하고 Workspace와 기능에 동일한 Store를 제공한다. 외부교환 helper는 명시적으로 주입한 보고서 경로 제공자를 사용하여 현재 operation의 소유 디렉터리에 기록한다. 전송은 runtime의 binding·완료 receipt 검증을 거친다.

### Python 구현 경로와 검증

Python 호출부는 기능별 실제 구현을 직접 import한다. `rhinobeyond` 바로 아래에서 다른 모듈을 연결하던 15개 Python 호환 파일은 제공하지 않는다. 외부 Python 소비자도 아래 기능 경로를 사용한다. MCP 도구 이름·schema를 유지하고 자산 URI는 `rhinobeyond://`를 사용한다.

| 실제 Python 경로 | 모듈 |
|---|---|
| `rhinobeyond.model` | `modeling_policy`, `modeling_setup`. 기존 `rhinobeyond.features.modeling`의 두 모듈에서도 같은 함수를 가져올 수 있다. |
| `rhinobeyond.features.grasshopper` | `ghx_parser` |
| `rhinobeyond.asset` | `asset_repository`, `asset_passport`, `model_index`, `library_index`, `drawing_assets`, `drafting`, `preparation`, `exchange` |
| `rhinobeyond.features.assets` | `drawing_assets`, `drafting`, 호환 import와 Rhino 패널의 `asset_repository` 진입점 |
| `rhinobeyond.features.exchange` | 기존 Python 소비자의 `exchange` 호환 import |
| `rhinobeyond.analysis` (기존 `rhinobeyond.features.structure` import 지원) | `native_structure`, `frame_solver`, `ec3`, `floor_loads`, `asset_loads`, `design_codes`, `structure_study` |

예를 들어 `from rhinobeyond.features.assets.drafting import load_triangles`로 가져온다.
GHX 파서의 실행과 가져오기 경로는 [Grasshopper 명세](grasshopper/SPEC.md)를 따른다.
비공개 generated-asset helper는 기능 모듈의 내부 인터페이스로 사용하며 새 공개 MCP 도구로 노출하지 않는다. 기존 resource URI·등록을 유지한다.

기능 검사는 [공개 호출 결과와 DB 재조회](tests/workflows/), 런타임 검사는 [프로젝트 공유·연결별 격리](../runtime/tests/)를 확인한다. 두 연결에서 실제 stdio로 공개한 설명과 스키마는 [통합 검사](../../tests/integration/test_stdio_contract.py)에서 대조한다. 실제 Rhino의 Undo/Redo는 별도 통합 검수 대상이다.
변경 종류별 실행기와 전제는 [개발 검사 안내](../../tests/README.md)를 따른다. `registration.py`는 실행 서버와 같은 기능 목록의 AST에서 도구 이름·실행명·등록 옵션을 읽는다. 문서 전용 등록 7개와 외부 연결 관리 5개는 단독 목록에 포함하지 않는다. 단독 목록에 있는 도구도 실행 분기에 따라 문서 연결이 필요하다.
`output_contracts.py`는 실행 경로별 스키마 복사본을 제공한다. `tool_declarations.py`는 실행 함수 등록과 입력 검증을 맡고, `tool_response.py`는 원래 실패 여부를 보존하며 공개 필드를 고르고 표시 모드를 적용한다. 카탈로그와 실제 worker는 같은 생성 스키마를 사용한다. beyond의 카탈로그 판독은 서버·기능 실행 코드·DB를 열지 않는다. 소스 fingerprint는 package 파일의 이동·추가·삭제와 생성 스키마의 변경을 감지한다.

스크립트 입력 검증·경로 확인·프리셋 조립은 `script/source.py`가 맡는다. `script/tools.py`는 준비된 소스만 한 번 전송한다. `analysis/model_export.py`는 원본 응답을 바꾸지 않고 엄격한 구조 모델과 대체 경로 허용 여부를 판정한다. `analysis/tools.py`가 내보내기와 해석을 실행한다.

`scene/membership.py`는 명시적 링크 하나의 변경 전후와 응답의 대상·연산·적용 여부를 대조한다. `scene/holons.py`는 기존 쓰기 트랜잭션 안에서 모델·그룹·등록 Scene과 관련 연결을 검증하며, 실제 변경이 확인된 경우에만 링크와 revision을 갱신한다. 응답이 유실되면 변경을 다시 보내지 않고 `scene_11-sync_holon` tool로 확인한다.

## 실행·관측 계약

문서·객체의 고정 관찰은 [Inspect](inspect/SPEC.md), 캡처·뷰 조작은 [Capture](capture/SPEC.md)를 따른다. [공개 RhinoCode](script/SPEC.md)와 [내부 Bridge 실행](../bridge/SPEC.md#private-bridge-c-recipe-반환값)은 각자의 반환과 완료 경계를 사용한다.

### 문서 전용 Codex 실행

[RhinoTerminal과 별도 창](../runtime/CONNECTION-SPEC.md#문서-전용-codex-실행)을 따른다.

## Scene·Component·계획

공통 건축 판단 원칙은 [RhinoBeyond 스킬](../../.agents/skills/rhinobeyond/SKILL.md), Scene·Holon 호출은 [공개 Scene 선언](../../TOOL-DECLARATIONS-CURRENT.md#scene)을 따른다. 구현 계약은 [Scene·Holon 등록·계층·동기화](scene/SPEC.md)와 [계획 저장·참조](#계획-저장참조)에 둔다. 기존 Room·asset instance 검사의 범위는 [자산 안내](asset/SPEC.md#기존-glbscene-배치-장부)에 둔다.

`scene_07-list` tool은 프로젝트 전체에서 Scene 이름과 ID를 페이지로 조회한다. Holon 목록은 `scene_id`로 범위를 정하며 `recursive=true`로 자손을 포함한다. `scene_11-sync_holon` tool은 단일 Holon, Holon ID 배열, Scene 또는 연결 문서 중 한 범위를 갱신한다.

Component는 `component_registry=2`의 문서 private registry를 사용하며 객체에 관리 속성을 새로 기록하지 않는다. 실제 group 이름·멤버가 기준이고 upsert는 기존 group rename·membership 복구를 수행하지 않는다. semantic Undo와 group-table 생성·이름·삭제의 경계는 Component 계약을 따른다.

### 계획 저장·참조

Phase·Plan 참조, Step 선행 조건, 회차별 산출물과 revision의 동작은 [Plan 기능 스펙](plan/SPEC.md)을 따른다. [Plan 도구 선언](../../TOOL-DECLARATIONS-CURRENT.md#plan)에 각 도구의 입력과 결과를 정의한다.

## 재료·도면·자산

[재료 배정과 구법 메타데이터](model/SPEC.md#재료구축-레이어-구현), [빈 User Text 관측](inspect/SPEC.md), [기존 Layout과 Sheet 호환](asset/SPEC.md#layoutsheet-호환)을 따른다.

저장소 `asset/`, wheel `rhinobeyond/data/`, AppData 라이브러리의 배치는 다르다. 명시적 `RHINO_MCP_*_DIR`이 우선하며 기존 사용자 파일·manifest 상대 경로·계약/모델 해시를 보존한다. 다운로드한 community model과 원시 생성 파일은 기본 패키지에 포함하지 않는다. 자산·도면 도구와 단위·출처 계약은 [자산 안내](asset/SPEC.md)를 따른다.

## 도구 설명과 공통 지침

루트 [현행 툴 선언](../../TOOL-DECLARATIONS-CURRENT.md)에서 [패키지 스키마](public_contract_data.json)를 생성한다. `public_tool` 등록과 beyond 카탈로그가 이 데이터를 공용으로 읽는다. 새 클라이언트에서 보이는 실제 `tools/list`는 [공개 카탈로그](../../tests/integration/tool_catalogs.md) 및 [입출력 기준](../../tests/integration/tool_schemas.json)과 대조한다. 편집·재생성 절차는 [검사 안내](../../tests/README.md), 설계 작업 지침은 [RhinoBeyond 스킬](../../.agents/skills/rhinobeyond/SKILL.md)을 따른다.

## 조회와 작업자료 계약

[프로젝트 정보와 정책 계약](context/SPEC.md)에서 프로젝트 파일, Worksession, 현재 작업, 연결 진단을 다룬다.

문서·뷰 목록·객체 조회와 ID·페이지 규칙은 [inspect](inspect/SPEC.md), 실제 화면 변경과 이미지 저장은 [capture](capture/SPEC.md)를 따른다.
공통 봉투와 필드 선택은 [조회 응답 계약](QUERY_OUTPUT.md)을 따른다.

[연결과 작업자료](../runtime/CONNECTION-SPEC.md#공유-db와-작업자료)에서 프로젝트 경로·공유 DB·산출물·이전과 회수를 관리한다.

정책 리소스·초기화 안내의 [계약은 context](context/SPEC.md#정책-조회와-시작-안내)에 둔다.

## 프로필 원본

- 내장 원본은 `analysis/profiles/eurocode.json`, `profiles/construction_system/manifest.json`, `profiles/material/manifest.json`이다. 재료·구조 시스템 로더는 각 폴더의 `manifest.json`을 읽는다. 설계 기준 검색은 `analysis/profiles`의 JSON과 사용자 프로필을 읽는다.
- 명시적인 `RHINO_MCP_*_DIR`, `RHINOBEYOND_DESIGN_CODE_DIR` 및 일상 실행의 AppData 경로와 기존 파일은 보존한다. 개발 체크아웃과 오프라인 환경만 새 원본 위치를 사용한다. wheel은 `profiles`의 원본을 포함하고 최초 배치 시 기존 AppData `Materialfiles`, `Constructionfiles` 폴더로 누락된 파일만 복사한다.
- 기본 AppData의 재질이 이전 번들 정의와 일치하고 `layer_settings`가 생략돼 있으면 읽을 때 번들의 색상 설정을 보충한다. 직접 편집한 재질과 별도 경로의 라이브러리는 해당 파일의 값을 사용한다.
- `asset/asset_passport.py`와 `library_index.py`는 자산 전용 구현이다. 서버·CLI·생성기·배포 도구는 이 위치를 직접 가져온다.
- 외부 연결기는 프로필 JSON도 source fingerprint에 포함한다. 프로필이나 설명을 바꾼 뒤에는 해당 클라이언트/세션을 정상 종료하고 새로 시작한다.

## 공개 component 이름과 기존 데이터 호환

room·scene instance 관리 및 AABB 충돌 검사인 validate_scene_layout은 공개 API로 제공하지 않는다. Scene 조회도 rooms/instances 항목을 반환하지 않는다. 구조 하중은 실제 Rhino 자산 배치만 사용하며 scene_id 장부 인자는 제거한다. 기존 DB의 rooms/instances 및 revision 기록은 삭제하거나 변환하지 않고 보존한다.

Holon의 등록·조회·동기화·해제는 [Scene 공개 도구](../../TOOL-DECLARATIONS-CURRENT.md#scene)를 사용한다. Bridge 요청과 capability에는 내부 `design_component` 태그를 유지한다.
