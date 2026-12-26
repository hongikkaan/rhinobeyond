# RhinoBeyond 공통 구조

이 문서는 모듈 사이의 공통 경계와 문서의 진입점만 유지한다.
기능·검사·내부 구조의 현재 계약은 해당 모듈 문서에서 유지한다. 저장소 작업 지침은 [루트 AGENTS.md](AGENTS.md) 한 곳에서 관리한다.

| 모듈 | 책임 | 상세 계약 |
|---|---|---|
| MCP | 모델링·계산·자산 API와 단독 CLI | [SPEC](src/mcp/SPEC.md) |
| Runtime | 문서 시작·재개, RhinoTerminal·beyond·Dot, 세션과 공유 저장소 | [연결 경로](src/runtime/CONNECTION-SPEC.md) · [외부 연결기](src/runtime/beyond/SPEC.md) |
| Bridge | 두 RHP 진입점·빌드, 패널과 공용 Engine | [SPEC](src/bridge/SPEC.md) |
| 호환 진입점 | 기존 시작 버튼과 Python 환경 위치 보존 | [설명](src/engine/README.md) |

## 기존 설치와 공개 진입점

| 유지하는 주소 | 실제 소비자·현재 소유자 | 전환 조건 |
|---|---|---|
| `src/beyond/codex_host.py`, `rhinobeyond.runtime.desktop_runtime.run_desktop` | 기존 Codex command/args가 `src/runtime/beyond`의 host와 `src/runtime/desktop_runtime.py`를 실행한다. | 저장된 클라이언트 설정 전환 |
| `src/dots/dot_client.py` | 기존 Dot 명령이 `src/runtime/dot/dot_client.py`에 인자를 전달한다. | 기존 명령 사용 종료 |
| `src/engine`·`src/mcp/runtime`의 시작·정리 버튼, 후자의 Dashboard 버튼·`dashboard.ps1` | `RhinoBeyond 시작.cmd`·`RhinoBeyond 정리.cmd`·`RhinoBeyond DB Dashboard.cmd`가 `src/runtime` 실행기로 전달한다. 바로가기와 자동화도 새 파일명을 지정한다. | 사용자 바로가기·자동화 전환 |
| `src/mcp`·`src/engine`의 환경 준비·검사 스크립트, `src/rhp/tools/install_runtime.ps1` | 기존 설치 명령을 `src/runtime` 및 `src/bridge/tools`로 전달한다. | 설치 절차와 기존 자동화 전환 |
| `src/rhp/{RhinoBeyondBridge,RhinoBeyond}/plugin-runtime` | Rhino가 등록한 두 RHP와 인접 archive·DLL을 로드한다. 빌드는 `src/bridge`가 소유한다. | 별도 설치 이관 후 등록·로드 검증 |
| `src/engine/.venv`, `src/mcp/runtime/data`, `src/beyond/data`, `src/rhp/RhinoTerminal/data/sdk` | 클라이언트 Python·공유 슬롯·이전 실행/종료 기록·개인 SDK 위치를 유지한다. | 해당 설치·기록의 명시적 이관 |
| `src/mcp/features/modeling/PlanSection/{PlanSection.py,PlanSectionPDF.ps1}`, `features/components/scripts/true_overlap_preview.py` | Rhino 수동 명령·PDF 작업과 등록된 별칭이 각각 `drawing/PlanSection`과 `intersect` 원본을 사용한다. | 수동 명령·별칭 전환 |
| 기존 `rhinobeyond.features.*` 공개 import 및 `features/modeling/rhino3d-scripts/INTEGRATION.md` | 외부 Python 호출과 저장된 정책 안내가 기능별 원본·`script` 안내로 연결된다. | 사용 중인 import·저장 참조 전환 |

## 공통 경계

- 외부 연결기는 문서 Runtime의 확장 훅과 공용 Engine을 사용한다. MCP는 외부 연결기 구현을 참조하지 않고 Engine은 개별 호스트를 참조하지 않는다.
- [Runtime](src/runtime/CONNECTION-SPEC.md)은 문서 binding·수명과 공유 DB·작업자료를 관리한다. [Bridge](src/bridge/SPEC.md)는 문서 identity·native 완료·UI thread·Undo를 관리한다.
- 객체 identity는 정규화한 모델 경로와 Rhino GUID의 조합이다. 기존 모델·DB·라이브러리, 공개 schema와 plugin identity를 보존한다.

## 소유권과 의존 방향

| 소유 모듈 | 구현·검사 위치 | 허용하는 의존 관계 |
|---|---|---|
| MCP | `src/mcp`의 공용 코드·기능 폴더, `release_validation`, `tests` | Python 라이브러리와 Rhino의 기존 전송 계약. 외부 연결기 구현을 import하지 않는다. |
| 외부 연결기 | `src/runtime/beyond`의 host/worker·catalog와 테스트, `src/runtime/dot` 클라이언트 | MCP 실행기의 검증·구성 훅, native Engine. MCP 내부 정책을 외부 연결기에 복제하지 않는다. |
| Native Engine | `src/bridge/Engine`, 그 안의 `tests` | Rhino·플랫폼 API. 개별 호스트 프로젝트를 참조하지 않는다. |
| Bridge | `src/bridge/RhinoBeyondBridge` 및 자체 `tests` | Engine, MCP 소유 C# 모델링·조회 코드와 재료 정책, 아래 패널·Terminal 소스. |
| RhinoTerminal | `src/runtime/RhinoTerminal/src`, `tests` | Engine과 MCP 실행기. 기존처럼 Bridge RHP에 컴파일된다. |
| 패널·구조해석 UI | `src/bridge/Asset_Panel`, `src/mcp/analysis/native` | 기존 Bridge 계약과 MCP 소유 기능 코드. 패널 웹 원본은 Python wheel과 RHP archive가 함께 사용한다. |
| 통합 | 루트 `tests`, `src/bridge/tools`의 설치·배포 검사 | 모듈 간 schema·패키징·native 실행 파일의 일치 여부를 검사한다. |

Bridge는 MCP 기능의 native 원본을 컴파일한다. 패널 웹 원본은 Python wheel과 RHP archive가 함께 사용한다. 공유 소스를 변경하면 해당 소비자의 검사와 빌드를 함께 확인한다.

## 공통 안내

- [작업 원칙·설치·배포](AGENTS.md)
- [기능별 사용 문서](README.md)
- [공개 선언의 실제 stdio 스냅샷](tests/integration/tool_catalogs.md)

모듈 내부만 변경되는 작업은 이 문서를 수정할 필요가 없다. 공통 의존 방향이나 설치·저장소 계약이 실제로 바뀔 때만 함께 갱신한다.
