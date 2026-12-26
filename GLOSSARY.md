# RhinoBeyond

Rhino 작업의 설계 단위와 사용자가 선택하는 연결 경로를 구분한다.

## 설계 단위

**프로젝트 파일 (Project File)**:
프로젝트 기록에서 파일명으로 식별하는 파일. 카탈로그에 등록된 프로젝트 파일을 Plan과 Scene에서 선택할 수 있다.

**Worksession 첨부 파일**:
현재 Rhino Worksession에 참조로 붙어 있는 모델. 프로젝트 카탈로그 등록 여부는 첨부 상태와 별도로 정해진다.

**Scene**:
특정 공간에서 일어나는 행태·프로그램·장면·가치의 맥락.
_Avoid_: 모델 파일 전체를 뜻하는 Scene

**Ontological_Holon (홀론)**:
Rhino 그룹으로 묶인 건축 요소와 그 요소들이 함께 가능하게 하는 일. `meaning`을 수정할 수 있고, Scene 연결이 없어도 등록이 유지된다. 여러 Scene에 연결되면 같은 의미를 공유한다.
호출 이름은 `ontological_holon`, DB 등록 테이블은 `ontological_holons`를 사용한다. 공개 입력·출력은 `holon_id`·`holon_ids` 계열로 통일한다. 기존 ID 값과 Rhino 내부 저장 형식은 유지한다.
_Avoid_: Design-Component, 설명 없는 Component, 일반 group과 동의어인 Component

**일반 group**:
함께 선택·편집할 실제 객체의 묶음. 의미 단위로 등록되는 것과 별개다.
_Avoid_: 자동 등록된 ontological_holon

**block**:
하나의 실물 형상 정의를 여러 위치·회전·축척으로 재사용하는 구성.
_Avoid_: 자산 배치 대장의 Instance

**배치 인스턴스**
모델 안에 놓인 개별 **block** 객체. 같은 벤치 정의를 1층과 2층에 한 번씩 놓으면 두 배치 인스턴스가 각각 자기 층을 가진다.

**구조 역할**
벽·보처럼 해당 모델 부재가 맡는 역할. 같은 재질로 만든 부재들도 서로 다른 구조 역할을 가질 수 있다.

**구축 상세**
특정 객체의 접합이나 시공 방법을 사람이 읽도록 적은 설명.

**구법 참조**
객체에 적용한 구법을 라이브러리에서 다시 찾을 수 있는 식별 정보.

## 계획과 반복 작업

**Phase**:
프로젝트의 Plan을 묶는 상위 계획 단위. Plan은 Phase를 하나 선택하거나 비워 둘 수 있다.

**Plan**:
목표와 Step 정의를 가진 작업 단위로, Dashboard에서는 Plan으로 표시한다. Plan은 등록 프로젝트 파일을 여러 개 연결할 수 있다. Plan 상태는 Step 상태와 독립이며 완료는 사용자가 판단한다.

**Step**: Plan 안의 고유 작업 단계. UUID인 step_id와 유형인 step_type/표시 이름을 구분한다. 같은 UUID가 여러 Loop에서 유지된다.

**Loop**: 같은 Plan을 수행하는 회차. 1부터 시작하며 최신 회차만 수정한다. 회차 자체의 진행·중단·완료 상태는 없고 Plan·Step에 상태를 기록한다. loop_no=0은 실행 전 기록의 식별값이며 실행 Loop가 아니다.

**Revision**: Plan·Step 메타데이터가 바뀔 때 자동 저장되는 전체 상태 기록. Plan ID + Loop 번호 + 해당 Loop의 revision 번호로 식별하며 파일 내용이나 Rhino 형상 백업은 아니다.

## 제품과 연결 경로

**RhinoBeyond**:
Rhino에서 건축 모델·도면·자산을 다루는 전체 작업 환경. 문서 전용 MCP 서버도 이 이름을 사용한다.
_Avoid_: 전체 환경을 뜻하는 beyond

**RhinoBeyond의 MCP 기능**

**Plan**의 **Step** 선택, 도면 생성, 자산 배치처럼 RhinoBeyond에서 도구로 제공하는 작업과 그 결과를 정하는 규칙.

**RhinoBeyond 런타임**

**RhinoTerminal 연결**과 **Codex 직접 연결 (beyond)** 등에서 사용할 문서를 정하고 작업 세션을 시작·유지·종료하는 부분.

**RhinoBeyond 브릿지**

연결된 Rhino 문서를 확인하고, 그 문서에서 요청받은 기능을 실행하도록 이어 주는 공통 부분. 문서 변경을 Rhino의 실행 취소 기록으로 묶는 기능을 포함한다.

**beyond**:
외부 Codex에서 RhinoBeyond에 직접 연결할 때 사용하는 MCP 연결기의 이름.
_Avoid_: 전체 RhinoBeyond 환경의 이름

**RhinoBeyond 플러그인**:
beyond의 요청을 Rhino 문서에 연결하는 Rhino 플러그인.

**Codex 직접 연결 (beyond)**:
Rhino가 있는 Windows 컴퓨터의 외부 Codex가 beyond를 통해 RhinoBeyond에 직접 연결하는 경로.
_Avoid_: 도구 전달 여부를 확인하지 않은 위임 연결

**RhinoTerminal 연결**:
Rhino 안의 PowerShell에서 codex 또는 agy를 시작하고 클라이언트의 연결기로 작업 문서를 선택하는 경로.
_Avoid_: 외부 Codex 연결

**외부 연결기**:
Codex 등 외부 로컬 MCP 클라이언트와 Rhino 간 연결을 관리하는 beyond 모듈.
_Avoid_: RhinoTerminal

**문서 전용 세션**:
시작할 때 선택한 Rhino 문서에 묶인 RhinoBeyond 작업 세션. 일반 셸에서 클라이언트를 시작하는 것만으로는 문서가 바인딩되지 않는다.
_Avoid_: 외부 창이라는 이유만으로 beyond 연결이라고 부르기
