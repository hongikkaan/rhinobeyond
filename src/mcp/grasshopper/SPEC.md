# Grasshopper 라이브러리와 캡슐

[공개 도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#grasshopper)에서 입력, 응답과 선택 필드를 관리한다.

- [라이브러리 색인](library.py)은 시작 시 GHX·GH·JSON을 이름으로 색인하고 유효한 캡슐 매니페스트를 공유 SQLite에 반영한다. [레지스트리](store.py)는 감사 상태와 기능 필터를 관리한다.
- [조회](lookup.py)는 GHX, GH, JSON 순으로 원본을 선택한다. [파서](ghx_parser.py)는 컴포넌트명과 설명을 추출하고 옆에 있는 캡슐 매니페스트를 공용 캡슐 목록보다 우선한다. 이 경로에서는 Grasshopper 솔버가 실행되지 않는다.
- [정의 실행](execution.py)은 등록·감사 상태와 입력 포트를 검사한 뒤 문서에 연결된 Bridge로 요청한다. [Rhino 실행기](native/GhDefinitionRunner.cs)는 바인딩된 문서에서 포트의 정확한 NickName으로 값을 연결하고 정의를 푼다.
- 베이크 중 실패하면 그 실행의 Undo 기록으로 복구한다. 복구를 확인할 수 없으면 남은 베이크 GUID와 `requires_reconciliation`을 반환한다. 응답이 유실된 경우에도 실제 문서를 확인한 뒤 재시도를 판단한다. [부분 베이크 오프라인 검사](../../bridge/tests/CapsuleRecovery/Program.cs)가 이 경계를 확인한다.

설치한 패키지에서 `python -m rhinobeyond.grasshopper.ghx_parser <file.ghx>`로 파싱할 수 있다. 기존 `rhinobeyond.features.grasshopper.ghx_parser` 모듈 import와 실행도 지원한다.

캡슐 제작과 감사 절차는 [제작 가이드](../../../asset/capsules/AUTHORING.md)를 따른다. [제작 스크립트](authoring/)는 그 절차에서 쓰는 개발 도구다.
