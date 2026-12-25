# RhinoBeyond 용어집 (Glossary)

설계 세션에서 익환과 에이전트가 지시·질문·보고에 공유하는 핵심 용어와 경계다.

## Plan과 버전 진행

- **Plan**: 하나의 설계 주제·공간 문제 단위(`Phase → Plan → Version`).
- **Version (`Version 1`, `Version 2`, ...)**: 같은 Plan 안에서 제출과 피드백을 거쳐 시스템이 자동 넘버링하는 설계 회차(`Version_01`, `Version_02` 폴더 자동 생성; 에이전트가 `v01`/`v02`를 수동 기입하지 않는다).
- **Plan 생애주기 3모드 (`plan_03-set_working`)**: `start`(작업 착수/이어하기) → `next_version`(현재 버전의 `takeaways`·`design_rationale`·`output_refs`·`feedback` 마감 후 다음 Version 자동 생성) → `complete`(사용자 확인 후 완료 처리 및 불필요 자료 정리 안내).
- **Grounding**: 이번 버전이 출발하는 현재 공간·장면·도면의 확인된 현황과 기준(직전 버전의 발전 내용과 피드백을 반영해 갱신).
- **Goal**: 합의된 설계 방향·범위·고정 조건·열어둔 탐색 기준.
- **Takeaways**: 작업 로그(`~했다`)가 아니라, `Grounding`에서 출발해 이번 버전에서 **발전·구축된 설계안의 공간·구축·동선 변화와 확인된 결과**.
- **Design Rationale**: `Takeaways`에 담긴 설계 발전을 이끈 **발상·문제의식·트레이드오프 판단 근거**.
- **Output Refs**: 이번 버전에서 만들어 제출한 구체적 산출물(제출 PDF, 검토 Layout/PNG 등). 작업 중인 `.3dm` 프로젝트 파일은 여기에 넣지 않고 `file_name`에 등록한다.
- **Feedback**: 이번 버전의 `Output Refs`에 대한 익환의 피드백·스케치·지적. 비어 있으면 진행 중, 채워지면 다음 버전 `Grounding`으로 넘어가는 연결 고리다.
- **진행 읽기**: 별도의 강제 스텝 절차 없이, 어느 필드가 채워져 있는지(`Grounding → Goal → Takeaways + Design Rationale + Output Refs → Feedback`)로 현재 Plan의 진행 상태를 자연스럽게 판별한다.

## 모델과 공간 단위

- **Scene**: 설계를 발전(Develop)시키는 공간·프로그램·행태 단위.
- **Holon (`ontological-holon`)**: Scene을 성립시키는 건축적 의미 단위(실물 부재 묶음 + 그 구성이 가능하게 하는 사용·역할). 영속 Rhino Group GUID에 연결한다.
- **Group vs Block**: Group은 함께 선택·편집하는 묶음(복사본에 변경 전파 안 됨), Block은 공유 정의(definition 수정 시 모든 instance에 전파).

## 뷰와 도면 단위

- **NamedView**: 도면(평·단·입면)과 대등한 **공간 사고의 매체**. 고정된 투영·클리핑·시점을 유지해 공간 관계가 어떻게 달라지는지 일관되게 검토·비교한다.
- **Layout / Detail**: Layout은 도면 시트(한 Layout = 한 도면), Detail은 그 시트에서 ModelSpace나 PlanSection을 비추는 창.
- **PlanSection**: 3D 모델에서 추출한 2D 평·단면 객체. 원본 수정 후 `Update`로 갱신하며, 2D 선의 3D 원본은 `drawing_08-resolve_plan_section_sources` tool로 역추적한다.
- **Outdated Layout vs 유효 맥락 시트**: 같은 범위·도면을 새 회차로 대체해 더 이상 쓰지 않는 시트는 outdated(정리 대상), 판단 근거가 되는 기준 평·단면이나 승인 완료된 시트는 유효 맥락 시트(유지 대상).

## 작업 성격과 정렬

- **구현(Develop)**: 미리 정한 답을 그대로 옮기는 출력이 아니라, 모델링·구축하면서 공간을 시험하고 발전시키는 과정.
- **Chores vs Develop**: 피드백 스케치에서 기계적·구축적 수정(잘못된 슬래브·벽 정리, X 표시 제거, 부재 합치기/면 정리)은 **Chores**, 열려 있는 공간 구성·동선 탐색은 **Develop**으로 구분한다. Chores를 먼저 확실히 끝내거나 누락 없이 추적한다.
- **DB·메타데이터 Align**: `.3dm` 객체·메타데이터(`Floor`, `structural_role`, `category`, `material_id`, `construction_detail`)와 `.almond/scene.sqlite3`(Scene·Holon·Plan 참조)의 불일치를 대조·정정하는 작업(`workflow="db_metadata_align"`).
- **문서 Align**: 설계 변경 뒤 프로그램표·면적표·Knowledge Base·Plan 기록이 최신 모델·도면과 어긋나지 않게 맞추는 작업(`workflow="document_align"`).
