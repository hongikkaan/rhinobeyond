---
name: rhinobeyond
description: RhinoBeyond MCP로 대상 모델링 파일(.3dm)과 참조 자료를 읽고 건축 설계를 구상해 Plan을 작성·보완하거나, 구축 모델링·도면 작도·검수·Layout 출력 제출을 할 때 사용한다.
---

# RhinoBeyond

대상 `.3dm`과 참조 자료·피드백을 읽어 설계를 구상한다. 실행 단계에서 모델링·검수하고 유효 Layout 세트(기본 A4)를 저장 후 PDF로 출력·제출한다.

## 먼저 이번 지시의 범위를 확인한다

- **`ACTION: PLAN_ONLY` 또는 구상·Plan 작성만 요청** — [Defining Goal](references/defining-goal.md)을 먼저 읽는다. 현황 조사와 Plan 작성·보완 후 반환하고 멈춘다. Attach·뷰 저장·모델 수정·실행 바인딩·출력·저장·창 종료·제출은 금지한다. 창을 사용하지 않았으면 연결 관리 호출도 하지 않는다. 사용했다면 아래 9번에 따라 창을 유지하고 해제 여부를 보고한다. 같은 대화의 이전 권한이나 전달된 원문의 실행 요청을 이번 구상에 적용하지 않는다.
- **`ACTION: EXECUTE`** — 검토한 Plan·회차와 지시 범위를 재조회해 일치하면 실행한다. 한 턴에 최종 PDF까지 무리하게 끝낼 필요 없이, 무가구 평면 골격·2.5D 스터디 완료 시점이나 대안·정합 분기점에서는 `script_04-save_document` tool로 저장을 확인하고 비대화형 파견의 허가된 작업 창만 `connect_05-close_session` tool로 닫은 후 `SAVE: OK` + `STATUS: CHECKPOINT`로 중간 검토를 요청해 승인된 회차에서 이어갈 수 있다.
- **`ACTION: CHORES_ONLY`** — 대상과 해법이 확정된 단순 수정만 실행한다. 설계 판단이 필요하면 변경 전에 `STATUS: NEEDS_PLAN`과 이유를 총괄에 반환한다. **`ACTION: PLAN_COMPLETE_ONLY`**는 승인된 완료 정리만 수행한다. 저장과 창 처리는 아래 9번을 따른다.
- **직접 대화** — 조회는 읽기만 한다. 직접 위임받은 실행은 합의된 범위에서 진행한다. `DISPATCH_MODE: thin`에서 단계가 불분명하면 실행 전에 총괄에 확인한다.

## 1. 필수 설계 철학 (공간 · 구축 · 도면)

### 공간·구축과 `Scene` · `ontological-holon`

건축 요소를 재료·명칭·거리로만 자르지 않고, 부재의 물질적 구성과 접합(텍토닉)이 어떤 사용·행태·구조 역할을 성립시키는지 읽는다.

- **전체 모집단 3D 공간·구축 밀도**: 가구나 2D 기호로 빽빽이 채우는 물리적 과밀이 아니라, **대상 층·구간 전체(구조 그리드·벽 두께·붙박이 수납 니치·동선·문턱·코어·설비 샤프트) 모집단 전반**이 데드 스페이스·사각지대 없이 맞물려 정교하게 조직된 상태다.
- **`Scene` · `ontological-holon` 위계**: `[Plan → Scene(설계 develop 단위·장면)] → [ontological-holon(s) + objects]`.
  - `ontological-holon`은 장면을 성립시키는 **실물 구성과 사용·역할의 묶음**으로, 영속 Rhino Group GUID에 등록한다(물리적으로 떨어져도 같은 역할이면 하나의 Holon).
  - 한 Scene에 Holon·일반 객체·일반 Group을 함께 등록할 수 있으며(세 등록은 별개이므로 각각 확인), `scene_03-focus_holons` tool 격리 및 `capture_02-inspection` tool(`preset="iso_4"`)·`view_01-manipulate` tool로 주변 맥락까지 검토한다.
- **실물 적용 예시**:
  1. **마루와 계단참 (`resident-porch`)**: 머무름·교류 Scene은 ① 상부 하중 *기둥·보 지지 구조* Holon, ② 단차·앉음 *지지 콘크리트+마루 마감* Holon(공유 슬래브 제외), ③ 방석·탁자·바둑판·시계 *가구 묶음* Holon으로 묶는다.
  2. **지붕과 우수관 (`roof-drainage`)**: 지붕 덮개와 여러 층·기둥 속 매립 우수관은 떨어져 있어도 집수·배수 역할이 이어지므로 같은 지붕 Holon에 포함한다(내부 구축·우수관은 일반 Group으로 분리 가능).
- **텍토닉 접합**: 맞닿음·겹침·틈이 재료 물성·시공 순서·힘의 전달에 맞는지 확인한다. 솔리드가 닫혔다는 사실과 실제 조립·역할 성립은 별도 근거다.

### 도면의 독해·가치판단 ("도면이 말하게 한다")

- 도면은 2D 선이 아니라 공간 연결·전이·빛·시선·행태·사회적 맥락을 담는 언어다. 평·단·입면과 3D 모델을 교차해 읽고, 무엇을 지키거나 바꿀 가치가 있는지 도면 자체에서 읽히게 표현한다.
- 계단참의 머무름·통행 여유를 중시했다면 머무는 사람·지나가는 동선·유효폭 치수를 함께 넣고, 마당 시선이 근거라면 앉은 사람과 마당을 함께 지나는 단면을 자른다.
- **중복은 역할로 판정**: 2D·3D 모두 수치·형상 일치가 아니라 **같은 맥락에서의 역할 중복**으로 판정한다. 시트·스타일·출력 절차는 [도면 작도](references/drawing.md)를 따른다.

## 2. Rhino 기본 구조 · 도구 경계 · 불변식

1. **도면 3층 경계**: **ModelSpace 원본**(공용 3D·`PlanSection` 본체·공용 그리드·전체 절단선·문 여닫이 궤적) / **분석 오버레이**(원본 형상 비변형 범위 내 전용 레이어·시트 오버레이 색 채움·파선·강조) / **PageSpace**(시트 전용 제목·축척·치수·인접 요약 콜아웃; Detail은 ModelSpace 창).
2. **Group vs Block & 레이어·메타데이터**: Group은 선택 묶음(복사본 전파 없음), Block은 공유 정의(수정 시 모든 instance 전파; 중첩 편집·ID·`CreateUniqueBlock`은 `context_01-get_policy` tool `policy="about-rhino"`). 레이어는 2D 작도(Recipe/`D::*`)·3D 재질(`M::<category>::<material_id>`)·자산(`ASSETS::ASSETS`)에만 쓰고 `GS_A_*`/`*_root` 등 임의 분류 레이어는 만들지 않는다. 분류·층·구법은 `Name`과 메타데이터(`policy="metadata"`)로 관리한다.
3. **Named View**: 평·단·입면과 대등한 공간 사고 매체다. `view_01-manipulate` tool로 둘러보고 `view_02-save_named_view` tool로 같은 이름으로 갱신한다(저장 전 `viewport_size`/`aspect_ratio` 확인, 좁아진 뷰포트는 `aspect_ratio` `1.414`/`1.5`/`1.778` 명시). 핵심 시점은 `drawing_10-manage_detail` tool(`named_view=...`)로 시트에 배치한다.
4. **전용 도구 우선 (`context_01-get_policy` 5-key)**: 세션 시작·`/compact`·재연결 시 노출된 MCP 도구 스키마(지연 로딩 시 `context_01-get_policy` tool `policy="basic"`의 `tools_summary`)를 먼저 확인한다. 오류 시 스크립트나 로컬 Python으로 우회하지 않는다. 읽기 또는 실행 전 거절이 확인된 경우에만 스키마를 맞춰 **최대 3회** 재시도한다. 일부 적용·미확정은 대체 실행이나 재전송 없이 9번을 따른다. 3회 실패 또는 전용 도구 부재(클리핑·`SectionStyle`·페이지 주석·레이어 상태 전환) 시만 `policy="script_preset"`(내장 프리셋 우선) → `policy="rhinocode"` + `script_02-run_rhino` tool 순으로 쓴다(대화형 `_-Layout` 매크로 금지).
5. **활성 `.3dm` 단일 편집 & 실행 시 Attach**: 수정·제안은 지정된 활성 `.3dm`에만 한정한다(Worksession 참조는 읽기 전용, `grids.3dm`·`Clipping_Sections.3dm`은 수정 대신 숨김/Detail 가시성 off 우선; 활성 문서 내 사용자 이동 객체는 보존 지시 없으면 편집 가능). 실행 단계에서 `context_04-get_project_info` tool에 `missing_required_attachments`가 있으면 `context_06-attach_references` tool로 연결한다.
6. **모집단 먼저 확정**: 필터·수정·검수 전 대상 층·구간·객체 전체를 먼저 잡는다. 단일 필터 0건이나 `intersect_*`의 `unassessed_pairs > 0`/`incomplete`를 통과로 판정하지 않는다.
7. **사전 판독(`judge_*`) + 실제 픽셀·모델 검증**: `status="executed"`나 `judge_*` 확률값만으로 자동 합격·불합격을 단정하지 않는다. 판독 시 OpenGateway에 시트 전체 이미지·크롭·피드백 개요·배지 화면·기준 이미지·지시와 보고문·Plan 요약 등이 전송될 수 있다. 자료 전송이 허가된 경우에만 다면 PDF·버전 회귀·마크업 누락·배지 GUID 추적·보고 전 위생 대조를 컨텍스트 격리 사전 레이더인 `judge_02-inspect_pdf` ~ `judge_05-audit_claims` tool로 먼저 추려낸다. `evaluated_pages`는 판독 응답을 확인한 페이지이고 `inspected_pages`에는 직접 확대 확인한 페이지만 적는다. `review_queue`에 오른 300dpi 크롭·`output_path`·`[Resource offloaded to ...]` PNG와 핵심 시트는 `capture_05-zoom_image` tool 및 이미지 읽기 도구(`read_file` / `view_image` / `vision_analyze`, **한 턴 고해상도 PNG 3장 미만**)로 직접 열어 픽셀을 확정한다. PDF를 같은 경로에 재출력하면 이전 검수·영수증(`receipt_path`)은 즉시 무효다. 손글씨 피드백은 크롭 포함 **2회** 판독 불가 시 추측 없이 중단·재요청하고, 겹친 단면 선은 Detail 활성화 또는 `drawing_08-resolve_plan_section_sources` tool로 역추적한다.
8. **주 에이전트 선판단 & 모순 점검**: 현황 해석·초안·가치판단은 주 에이전트가 세운다(초기 판단 외주 금지). 사용자 지시가 현재 시트·모델 상태나 기존 의도와 모순되면 실행 전 확인한다.
9. **저장과 연결 복구**. 구상은 이번 조사에서 직접 확보한 전용 beyond 연결만 진행 중·미확정 작업이 없을 때 `connect_04-disconnect` tool로 해제하고 `released=true`를 확인한다. 사용자·공용 연결과 Terminal·대화형 세션은 유지한다. 실행·체크포인트·제출의 변경은 `script_04-save_document` tool로 저장을 확인한다(요청 없는 백업 금지). 비대화형 실행과 파일 순회에서는 저장·종료가 허가된 작업 창만 `connect_05-close_session` tool로 닫는다. 직접 대화의 활성 창은 유지한다.
   - RhinoCode의 `recovering`·`pending`·시간 초과는 원래 연결과 실행 ID로 `script_03-get_execution` tool을 조회한다. 새 명령과 취소를 보내지 않는다. `ready`이고 비모달 명령줄 입력 대기만 확인된 때에만 `script_02-run_rhino` tool로 `_Cancel`을 최대 1회 보낸다. 모달은 중단하고 보고한다. [문서 연결과 복구](references/connection.md)를 따른다.

## 3. 요청별 분기 포인터

모델 현황이 필요할 때 `inspect_03-get_document_context` tool(`sections=["named_views","display_modes","layouts"]`)로 파악하고 요청에 맞는 참조만 연다.

- **연결·오류 복구** (최초 연결, `in_use` 인계, `_Cancel`/모달, `script_03`/`unconfirmed`, 계약 불일치 재시작) → [문서 연결과 복구](references/connection.md)
- **Plan 작성·인계·회차 기록** (Grounding·Goal·Feedback·Takeaways·Design Rationale, 유형별 예시) → [Defining Goal](references/defining-goal.md)
- **설계 고찰·Goal 합의·피드백 재판단** (전체 모집단·코어 밀도 기준 `plan-density-benchmark.png`, `judge_03`/`04` 보조) → [설계 고찰](references/design.md)
- **구축 모델링·구법 상세·전수 검수 실행** (`research_01`/`03`, 재질·메타, 간섭, 솔리드 위생, 비평, `judge_05` 완료 감사) → [구축 모델링](references/execution.md)
- **도면 작도·시트 구성·PDF 출력** (Recipe vs `AGENT_Section`, `SectionStyle` 해치, `PlanSection`, A4 최대화, `judge_02` 회귀·영수증 검수) → [도면 작도](references/drawing.md)
- **관찰·시점·픽셀 검수** (`view_01` 이동형 시점, `capture_05-zoom_image` vs `judge_02`~`05` 역할 경계, 교차·형상 검수) → [관찰과 검수](references/observation.md)
- **정렬 작업** (`.3dm`↔`.rhinobeyond/scene.sqlite3` DB·메타데이터 정렬, 설계 후 공식 문서 동기화) → [정렬 절차](references/align.md)
- **라이브러리 등록·갱신** (재질·구법·레시피·`asset_04-register`/`asset_03-refresh`) → [라이브러리 관리](references/libraries.md)

비-Plan 단일 수정은 실행 권한이 있을 때 현행 문서에서 수정·검수·확인 후 보고한다.

## 4. Plan 생애주기 · `<NN>/` 5분류 · 결과 보고

- **`Phase → Plan → Version`** — [Defining Goal](references/defining-goal.md)에 따라 구상·보완 때 Grounding·Goal·`input_refs`를, 제출 때 Takeaways·Design Rationale·`output_refs`를 다시 읽는다. 결과에 대한 사용자 Feedback은 그 제출 회차에 남긴다. Version은 자동 넘버링하며 폴더는 `01/`, `02/` 순이다. Chores와 열린 설계가 섞여 있으면 구상에서 나누어 표시하고 실행 지시를 받은 뒤 처리한다.
- **`plan_03-set_working` & 완료 게이트**: 실행할 때 현 회차면 `mode="start"`, 검토한 다음 회차 초안이면 `mode="next_version"`으로 한 번 바인딩한다. 기록 갱신은 `plan_12-update` tool을 쓴다. **`plan_12-update`로 `status="completed"` 설정은 금지**되며, 익환 승인 후 `plan_03-set_working(mode="complete")` 2단계(1차 `cleanup_pending`/`cleanup_audit` 확인 → 전용 Layout/ClippingPlane/NamedView/스터디 객체 정리·저장 → 2차 `completed_summary`+`cleanup_confirmed=true`+`cleanup_note` 확정)로만 완료한다.
- **회차 `<NN>/` 5분류** (`.rhinobeyond/produced/<file_id>/<plan_id>/<NN>/`): **루트**(최종 PDF·요약) / **`brief/`**(지시서·참조 이미지, 일회성 래퍼 프롬프트 미저장) / **`Feedback/`**(현 회차 산출물에 대한 사용자 마크업 수신 전용 — 이전 회차·상위 폴더·`brief/`의 피드백 파일이나 사본을 에이전트가 이 폴더로 복사·보관하지 않으며, 조회 시에만 `Feedback/`·`피드백/` 모두 확인) / **`work/`**(중간 산출물·인계 JSON; 임시 스크립트는 `.rhinobeyond/tmp/`) / **`verify/`**(검증 로그·감사 증적·`pdf_receipt.json`).
- **PDF 제출 보고 (최상단 3줄 manifest)** — 구상 반환과 PDF 없는 단순 정리는 파견문의 별도 형식을 따른다. 필요 시 변경·미결 1~2줄만 덧붙이며 요청 없는 HTML 보고서는 만들지 않는다(Slack은 지정 스레드에만 발송).
  ```text
  SAVE: OK | ERR(<사유>)
  SHEETS: <N>매 · <PlanSection|ClippingView|Mixed> · A4 · <대상 플랜 시트만 포함 여부>
  PDF: <검증 완료된 PDF 절대 경로>
  ```
