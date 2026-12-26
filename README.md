# RhinoBeyond — 개인 Rhino 작업 환경

Rhino 8의 모델링·도면·자산·구조해석을 공통 MCP 도구·Engine·외부 연결기로 구성한 개인 포크입니다.
Bridge·패널·RhinoTerminal은 하나의 RHP, RhinoBeyond는 별도 RHP로 구성됩니다.

- [작업 지침·설치·실행·빌드·검증](AGENTS.md)
- [저장소 구조와 데이터 계약](SPEC.md)
- [용어](GLOSSARY.md) · [RhinoTerminal·beyond 연결 경로](src/runtime/CONNECTION-SPEC.md)
- [모듈 소유권과 의존 방향](SPEC.md#소유권과-의존-방향)
- [Codex·외부 MCP 클라이언트 연결](src/runtime/beyond/SPEC.md#codex와-외부-mcp-클라이언트-사용)
- [Rhino 패널 사용법](src/mcp/asset/guides/rhino-archive-quickstart.md)
- [DB Dashboard — 프로젝트 현황과 Plan 조회](src/runtime/dashboard/README.md)
- [자산 검색·배치·도면·출처 관리](src/mcp/asset/SPEC.md)
- [RhinoBeyond 스킬](.agents/skills/rhinobeyond/SKILL.md) · [Scene·Holon 등록·계층·동기화](src/mcp/scene/SPEC.md) · [Phase·Plan·Step 저장·참조](src/mcp/plan/SPEC.md)
- [PlanSection: 단면 생성·업데이트·배치점 이동·PDF](src/mcp/drawing/PlanSection/README.md)
- [문서·객체 관찰](src/mcp/inspect/SPEC.md) · [화면 캡처](src/mcp/capture/SPEC.md) · [Bridge C# 반환값](src/bridge/SPEC.md#private-bridge-c-recipe-반환값)
- [공식 Rhino CLI·Python/C# 실행 지침](src/mcp/script/RHINOCODE-INSTRUCTIONS.md) · [구현 범위·현재 검증 상태](src/mcp/script/SPEC.md)
- [구조해석 사용법](src/mcp/analysis/guides/tutorial.md) · [native solver](src/mcp/analysis/SPEC.md) · [Karamba 경로](src/mcp/analysis/validation/SPEC.md) · [설계 코드](src/mcp/analysis/PROFILES-SPEC.md)
- [프로젝트 정보와 정책](src/mcp/context/SPEC.md) · [설계 조사](src/mcp/research/SPEC.md) · [구법 참조표](src/mcp/profiles/construction_system/SPEC.md)

이전 Codex 연결을 사용했다면 [일회성 전환 절차](src/runtime/beyond/SPEC.md#기존-설치-전환)를 따릅니다. 기존 Codex 등록이 이전 경로를 가리키는 경우 일상 폴더의 현행 경로로 갱신합니다. 이전 실행·종료 기록을 계속 조회하려면 같은 안내에 따라 기록도 옮깁니다.
열린 Rhino가 `connect_01-list_up`에 보이지 않으면 [RhinoBeyond 등록 경로](AGENTS.md#일상-실행과-최초-설치)와 `AtStartup`(`LoadMode=1`) 등록부터 확인합니다. 올바른 RHP가 아직 로드되지 않은 프로세스에서는 공식 `Rhino.PlugIns.PlugIn.LoadPlugIn(fullPath)`로 기존 파일을 직접 로드할 수 있습니다. Python에서는 반환값이 `(LoadPlugInResult, Guid)`이며, 로드 후 실제 assembly 경로를 확인합니다. 이 방식은 로드된 구형 assembly를 교체하는 기능이 아닙니다.
일상 업데이트와 Python 의존성 확인은 [일상 환경과 업데이트](src/runtime/CONNECTION-SPEC.md#일상-환경과-업데이트)를 따릅니다. 기존 DB 이전, 작업 경로와 임시자료 회수 기준은 [공유 DB와 작업자료](src/runtime/CONNECTION-SPEC.md#공유-db와-작업자료)에 있습니다.

## 이전 협의와 검수 기록

개편 전 티켓, 보류 판단, 실검수 결과와 당시 카탈로그 검사 스크립트는 [고정 Git 기록](https://github.com/hongikkaan/rhinobeyond/tree/73f90523cbf76011e55ff6e4be5316e961ed4bc1/.scratch)에서 확인합니다. 링크의 개인 저장소 주소는 이관 후 기준입니다. 현행 카탈로그 검증은 [실제 stdio 계약 검사](tests/integration/test_stdio_contract.py)와 [공개 선언 편집·생성 절차](tests/README.md#공개-선언-편집과-생성)를 따릅니다.
