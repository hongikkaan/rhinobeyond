# 구축 모델링과 검수 실행

구상·보완 파견은 [Defining Goal](defining-goal.md)의 검토 요청에서 마친다. 실행 지시를 받으면 검토한 회차의 Grounding·Goal·입력 근거와 현행 모델을 대조한다. 전제가 달라졌으면 해당 변경 전에 영향받는 판단을 총괄에 돌려보낸다. 독립 Chores는 지시된 수정·검증·저장만 수행한다. 제출 요청이 없으면 PDF를 만들지 않는다.

*(2D 도면·Detail·해치·시트 배치·PDF 출력의 상세 절차는 [도면 작도와 시트 구성](drawing.md)을 따른다.)*

## 1. 구축 모델링 원칙

- **전용 도구 우선**: 세션 시작·`/compact`·재연결 시 현재 세션 MCP 도구 스키마(`policy="basic"`의 `tools_summary` 포함)를 확인해 전용 도구를 우선한다(`context_06-attach_references`, `drawing_09-manage_layout`, `drawing_10-manage_detail`, `model_02-update_metadata`). 실패 시 유효 인자로 **최대 3회** 재시도하고, 3회 실패 또는 전용 도구 부재 시만 `policy="script_preset"`(내장 프리셋 우선) → `policy="rhinocode"` + `script_02-run_rhino` tool(긴 코드는 `.almond/tmp/` `script_path` + `compact_output=true`, 대화형 `_-Layout` 매크로 금지)을 쓴다. 모델링·PDF 출력 전 `plan_03-set_working` tool(`mode="start"`)로 활성 Plan을 바인딩해 산출물이 `<NN>/`에 저장되게 한다.
- **모집단과 전파 범위 확인**: 이동·교체·삭제 전 대상 층·구간 전체 후보, 실제 소속·인접 부재, 전파 범위를 확인한다. 그룹 편집 시 멤버를 누락하지 않으며, Group·Block 중첩 편집 전 `policy="about-rhino"`를 읽는다. 슬래브·벽 교체 시 겹침 잔여 레이어를 남기지 않는다. 편집은 지정된 활성 `.3dm`에만 한정한다(Worksession 참조는 읽기 전용; 활성 문서 내 사용자 이동 객체는 보존 요청이 없으면 편집 가능).
- **재료·레이어·메타데이터**: 개략 평면(schematic) 단계에서는 실 구획을 구조 기둥 그리드에 정렬하고, 명시 요청 없이 다층 시공 마감(벽 마감·방수 등)을 조기 모델링하지 않는다. 재질은 `model_04-list_materials` tool에서 실제 `material_id`를 확인해 `model_01-assign_material` tool로 지정하며, 레이어는 `M::...`·`ASSETS::ASSETS`·`D::*`/Recipe만 사용한다(`GS_A_*`·`*_root` 등 임의 분류 레이어 금지). 마감재는 슬래브 상면을 복사해 `ExtrudeSrf`/`OffsetSrf`로 두께를 만든 뒤 바로 `model_01-assign_material` tool로 재질을 부여한다. `construction_detail`은 `research_01-get_construction_guidance` tool의 등록명(`system_id`)만 기록하며, 비-상세 지오메트리에 잘못 남은 상세 키는 `model_02-update_metadata` tool(`clear_keys`)로 재질·레이어 변경 없이 정리한다.
- **간섭 조사·해결**: `intersect_01-find`·`intersect_02-resolve` tool에서 의도한 맞닿음과 실제 간섭을 구분한다. `intersections=0`이라도 `unassessed_pairs > 0`, `assessment="incomplete"`, 또는 `intersection_recheck_failed`가 있으면 통과로 판정하지 않고 실제 형상·단면에서 직접 판정한다.
- **실행 미확정 복구**: 일부 적용·시간 초과·차단 시 [문서 연결과 복구](connection.md#실행-결과가-불명확하거나-막힐-때)를 따른다.
- **구축 위생과 단면 스윕**: 동일 연속 부재(벽 상·하인방과 소속 벽체, 창호 유리 주변 내부 프레임끼리·외부 프레임끼리 결합 — 유리는 별도 유지)는 `BooleanUnion`/`Join` + `MergeAllCoPlanarFaces`로 깨끗한 솔리드로 정리하되 바닥·벽·기둥·유리 등 서로 다른 구축 역할 부재는 분리 유지한다. 구현 중간·완료 직전 대상 Scene을 격리해 등각(`capture_02-inspection` `preset="iso_4"`)과 수평·수직 클리핑 평면 스윕으로 숨은 겹침·깨진 면·단차 오류를 점검한다. 도면에서 사용·행태를 드러내는 가구·인체·소품 자산이 없으면 만들어 `asset_04-register` tool로 등록·배치한다. 요청 없는 백업 `.3dm` 사본을 만들지 않는다.
- **Named View 수시 검토**: 중요한 변경마다 Scene의 기존 Named View를 관련 도면과 함께 되열어 구상을 검증하고, `view_01-manipulate` tool로 조정한 구도는 `view_02-save_named_view` tool로 같은 이름에 갱신한다(저장 전 `viewport_size`/`aspect_ratio` 확인, 좁아졌으면 `aspect_ratio` `1.414`/`1.5`/`1.778` 명시).

## 2. 구축 상세 (Construction Detail)

재료·부재·접합 구법을 정할 때 적용한다. **기존 상세를 읽는 것과 Construction Detail 작업 모드를 바꾸는 것은 별개**이며, 작업 모드는 사용자가 명시적으로 확인한 뒤에만 바꾼다.

1. **구축 질문을 정한다.** 무엇을 지지하고 어디서 맞물리며 어떤 순서로 조립되는지 이번 설계 판단에 필요한 관계를 특정하고, 그 관계를 판단할 수준까지만 상세화한다.
2. **구법을 조회한다.** `research_01-get_construction_guidance` tool에서 확정 구법은 `system_id`로 찾고, 후보 비교는 시스템 종류·재료·경간 중 확인된 조건과 `field_groups=["rules"]`를 요청한다. 라이브러리에 맞는 구법이 없으면 `research_03-search_details` tool에서 출처 있는 상세를 찾는다(예비 깊이·간격·경간은 후보 선정 근거이며 구조·법규 판정은 각자의 근거가 필요함).
3. **반영하고 확인한다.** 모델링이 작업 범위에 포함되면 선택한 재료·부재를 배치해 지지·접합·조립 여유를 실물 모델에서 확인하고, 메타데이터는 현재 도구 명세·`policy="metadata"` 규약에 맞춰 기록한다. 보고에는 어떤 구법을 왜 골랐는지와 실제 모델 확인 범위를 남긴다.

## 3. 설계 비평과 재검수

- 구현 후 현행 도면과 관련 Named View를 주 에이전트가 먼저 직접 검토한다.
- 단독 세션에서 열린 공간 제안(**Develop**)을 구현했을 때는 동료 비평 서브에이전트에게 의도한 사용·구축, 구현 내용, 판단 근거 장면·단면을 설명하고 같은 도면·뷰를 놓고 반례와 대안을 검토한다. 명시적 Chores·적색 교정 반영·멀티 워커(`/swarm`) 실행·서브에이전트 호출 불가 환경에서는 주 에이전트가 Named View·단면·시트 대조로 직접 검수한다(열린 Develop에서 비평 도구가 없어 생략된 경우만 미검수로 표시).
- 반론이 결정을 바꾸면 주 에이전트가 도면·뷰·모델에서 직접 재고찰하고, 기존 합의를 바꾸는 변경은 익환과 방향을 맞춘 뒤 반영한다. 수정 후 같은 Named View와 평·단면에서 바뀐 관계와 새 문제를 재검수한다.

## 4. 출력과 완료 게이트

1. 실행 지시 때만 `plan_03-set_working` tool로 현 회차를 이어가거나(`start`), [검토한 다음 회차](defining-goal.md#검토를-요청할-때)를 열어(`next_version`) 활성 Plan을 바인딩한다. 이후 모든 산출물이 `<NN>/` 5분류(루트·`brief/`·`Feedback/`·`work/`·`verify/`)에 들어가는지 확인한다.
2. 대체된 outdated Layout과 그 시트 전용 ClippingPlane·NamedView는 정리하되(타 Plan·공용 자원 및 유효 맥락/승인 시트는 보존), 상세 규칙은 [도면 작도와 시트 구성](drawing.md)을 따른다.
3. `script_04-save_document` tool로 저장한다(해당 파일의 출력·검증까지 모두 끝나면 공용 참조 문서나 사용자가 GUI 유지를 명시한 단일 활성 문서를 제외하고 `connect_05-close_session` tool로 창을 닫는다; 세부 규칙은 [문서 연결과 복구](connection.md)).
4. `drawing_07-export_layouts_pdf` tool(`raster_mode=true`, 필요 시 `layout_names`/`layout_ids` 선별)로 활성 버전 폴더에 최종 PDF 1개를 출력한다. **최종 출력본**에 대해 `judge_02-inspect_pdf` tool(직전 회차 PDF가 있으면 `previous_pdf_path` 지정, `receipt_path`를 `<NN>/verify/pdf_receipt.json`에 `write_receipt=true`로 기록)과 `capture_05-zoom_image` tool + 이미지 읽기 도구로 `review_queue` 크롭 및 시트 구성을 실제 픽셀로 확정한다(이후 PDF를 재출력하면 반드시 재검수·영수증 갱신).
5. [실행과 피드백 기록](defining-goal.md#실행과-피드백-기록)에 따라 `plan_12-update` tool로 `takeaways`·`design_rationale`·`output_refs`(모델 `.3dm` 제외)를 기록하고 `plan_05-get` tool로 확인한 뒤, 보고 직전 `judge_05-audit_claims` tool(`plan_id`, `pdf_path`, 실제 확대 확인한 `inspected_pages`, `receipt_path`, `intersect_summary`, `layer_names`, 필요 시 `plotbox_check`·`agent_report`)로 미검수 페이지·영수증 불일치·`unassessed_pairs > 0`·비규약 레이어·플롯박스 초과·DB 참조 누락이 없는지 감사하고 최상단 3줄 manifest(`SAVE:`/`SHEETS:`/`PDF:`)로 보고한다.
6. **Plan 완료(`plan_03-set_working` tool `mode="complete"`, 익환 승인 후 — `plan_12-update` `status="completed"` 금지)**: 1차 호출의 `cleanup_pending`·`cleanup_audit`을 확인해 ① 최종 PDF 아카이브, ② 전용 outdated Layout·ClippingPlane·탐색 NamedView·숨긴 스터디 객체/레이어 연관 정리, ③ 후속 Plan의 `grounding`·`depends_on`·`input_refs` 연결, ④ `script_04-save_document` tool 저장을 마친 뒤 `completed_summary`·`cleanup_confirmed=true`·`cleanup_note`를 담아 2차 호출로 완료한다.
