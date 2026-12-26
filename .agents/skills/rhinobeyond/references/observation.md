# 관찰과 검수

검수할 관계와 합격 조건을 먼저 정한다. 도구가 `status="executed"`를 반환하거나 `judge_*` 확률값이 나왔다는 사실이 아니라 **실제 픽셀·형상·치수로 판정한 근거**가 검수 결과다.

## 1. 관찰할 대상과 뷰

- **도면**: `inspect_03-get_document_context` tool로 Layout과 `display_modes`를 찾고 `capture_04-defined_view` tool로 확인한다. 요소가 ModelSpace 원본·파생 단면에 있는지, Detail 시야·절단·표현에 있는지, PageSpace 주석에 있는지 가른다. 도면에서 드러난 결함은 `drawing_08-resolve_plan_section_sources` tool로 3D 원본까지 역추적한다. 도면 제작·표현 기준은 [도면 작도와 시트 구성](drawing.md)을 따른다.
- **3D 이동형 시점 검토**: 퍼스펙티브 모델 뷰를 이동하듯 둘러본다:
  1. `view_01-manipulate` tool(`set_camera`·`move`·`rotate`·`zoom`)로 이동하고 `capture_03-current_view` tool로 확인한다.
  2. 핵심 시점은 `viewport_size`/`aspect_ratio`를 확인한 뒤 `view_02-save_named_view` tool로 저장·갱신한다(패널 때문에 뷰포트가 좁아진 상태면 `aspect_ratio` `1.414`/`1.5`/`1.778`을 명시해 왜곡을 막는다).
  3. 저장 시점 복원은 `view_01-manipulate` tool(`operation="restore_named_view"`, `named_view=...`), 시트 배치는 `drawing_10-manage_detail` tool(`named_view=...`)을 쓴다.
  *(현재 뷰 조작이 Layout·평행 투영에서 막히면 원근 모델 뷰로 전환해 살핀다.)*
- **실제 픽셀 열기 & `capture_05` vs `judge_*` 2단 검수 경계**:
  - **컨텍스트 격리 사전 판독(`judge_02`~`05`)과 최종 픽셀 확정(`capture_05` + 이미지 읽기 도구)을 분리해 결합한다.** 다면 PDF나 마크업을 한꺼번에 고해상도 PNG로 열면 컨텍스트 폭주(HTTP 400)나 일부 시트 누락이 발생하고, 반대로 전체 평면 시트 1장만 모델에 던지면 정상 도면도 중첩으로 오판할 수 있다.
  - **도구별 선택 기준과 판정 한계**:
    - `judge_02-inspect_pdf` tool: **최종 제출 PDF**의 A4 규격·점유율·본문 암부·SHA-256 영수증(`receipt_path`, `write_receipt=true`) 계측 + 300dpi 우하단 축척·문자 밀집 크롭 판독 + `previous_pdf_path` 지정 시 페이지 번호 밀림을 보정한 이전/현재 300dpi 차분 회귀(벽체 소실·흑화) 탐지. 반환된 `review_queue` 크롭은 프로젝트 상대경로이므로 즉시 `capture_05-zoom_image` tool과 이미지 읽기 도구로 열어 눈으로 확정한다. **같은 경로에 PDF를 재출력하면 이전 영수증과 검수 기록은 즉시 무효가 되므로 재실행한다.**
    - `judge_03-audit_feedback` tool: 피드백 이미지/PDF에서 색상·원본 대비 차분 ROI(최대 6곳)를 클러스터링해 누락 쉬운 삭제 `X`·동그라미·손글씨 판독성을 분류하고, `after_path` 지정 시 수정본 동일 좌표를 1:1 대조한다. `ambiguous_handwriting_or_target` 크롭을 직접 열어도 **2회** 판독 불가면 추측하지 말고 중단·재요청한다.
    - `judge_04-inspect_view` tool: ① `mode="badge_pinpoint"`는 **`capture_03-current_view` 또는 `capture_04-defined_view` tool에서 `labels=true`로 찍은 캡처와 `labels_legend` 전용**(`capture_02-inspection` tool은 번호 배지 미지원)으로 Z-fighting·돌출·개구 가림 후보 Rhino GUID를 순위화한다. ② `mode="plan_zones"`는 평면 활성 영역을 5구역(`nw`·`ne`·`sw`·`se`·`core`)으로 나눠 미구획 보이드·가구 스탬프 과밀·출입문 누락/회전 간섭 후보를 짚는다.
    - `judge_05-audit_claims` tool: 완료 보고 직전 `.rhinobeyond/scene.sqlite3` 읽기 전용 Plan 기록(`output_refs` 실존·`.3dm` 혼입·작업로그성 `takeaways`), PDF 영수증 해시 및 `uninspected_pages`, `intersect_01-find` tool의 `unassessed_pairs`, 레이어 규약(`M::*`/`D::*`/`ASSETS::ASSETS`), 플롯박스 초과량(`plotbox_check`), 다중 지시 적용 범위와 보고 초안(`agent_report`) 과장 여부를 교차 감사한다.
    - `judge_01-review` tool: 표준 도구(`judge_02`~`05`)로 다루지 못하는 맞춤 국소 크롭 비교나 텍스트 범위 질문에만 쓰며, **전체 평면 시트 단독 중첩 판정이나 고정 확률 커트라인 자동 합불 판정에는 쓰지 않는다.**
  - **PDF·저장 PNG 직접 열기 가드**: 도구 응답의 `output_path`·`[Resource offloaded to ...]`·`judge_*` 크롭 PNG는 반드시 환경의 이미지 읽기 도구(`read_file` in Antigravity, `view_image` in Codex, `vision_analyze` in Hermes)로 직접 픽셀을 확인한다. `capture_05-zoom_image` tool(`pages=[1..N]` 120 dpi 합본 또는 단일 `page` 150 dpi `grid_overlay=true` → 의심 부위 `crop_box`/`regions` 300 dpi) 호출 시 **한 턴 고해상도 PNG 3장 미만**을 지킨다(`arch-tools`의 `pdf_to_png`는 외부 일괄 변환 요청 시만 사용).
  - 일반 캡처는 `save_mode="temp"`를 기본으로 쓰고, 중간·최종 보고용만 `save_mode="save"`(`file_name`)로 Plan 폴더에 보관한다. Scene 입체 격리·절단 스윕은 `capture_02-inspection` tool(`preset="iso_4"`)과 `inspect_03`의 `display_modes[].description`에서 고른 입체/절단 모드를 쓴다.

## 2. 객체 모집단과 전수 검수

- **모집단 먼저 확정**: 대상 문서와 공간 범위를 먼저 확정한다. 출발 기준에는 현행 객체·레이어뿐 아니라 기존·완료 Plan의 `input_refs`·`output_refs`와 `context_04-get_project_info` tool의 `missing_required_attachments`(`context_06-attach_references` tool로 즉시 연결)를 포함한다. 한 층·한 위치의 지적도 대칭·연속 층이나 동일 유형 부재 전체 해당 여부를 확인하며, 예시 표고·좌표만으로 전수 확인을 끝내지 않는다.
- **전수 조회와 메타데이터**: 누락 탐색·전체 검수에는 `inspect_02-get_objects` tool(`scope="document"`)을 쓰고, 페이지가 나뉘면 첫 페이지 `snapshot`을 `expected_snapshot`으로, `next_offset`을 `offset`으로 넘겨 끝까지 읽는다(문서 변경 후에는 첫 페이지부터 재시작). 단일 메타데이터 필터 0건으로 "없음"이라 단정하지 말고 `policy="metadata"`의 필터 레시피로 조건을 나누거나 공간 범위·이름으로 대조한다. 비-상세 객체에 잘못 남은 상세 메타데이터는 `model_02-update_metadata` tool로 정정한다.
- **형상·접합·구축 위생**: 경계 상자는 후보 탐색용이며, 면 맞춤·간격·겹침은 실제 형상·단면·치수로 대조한다. Scene 격리 상태에서 등각(`iso_4`)과 클리핑 스윕으로 숨은 겹침·틈·깨진 슬래브/벽을 확인하고, 화면에서 겹쳐 보이는 문제 부재의 GUID 특정이 필요하면 `capture_03`/`capture_04`(`labels=true`) + `judge_04-inspect_view` tool(`mode="badge_pinpoint"`)로 후보를 좁혀 실제 형상을 대조한다. 동일 연속 부재는 `BooleanUnion`/`Join` + `MergeAllCoPlanarFaces`로 정리하고 서로 다른 구축 역할 부재는 분리 유지한다.
- **간섭 및 재검증**: `intersect_01-find`·`intersect_02-resolve` tool에서 `unassessed_pairs > 0`, `assessment="incomplete"`, 재검사 실패 쌍은 통과로 세지 않고 실제 형상·단면으로 판정한다. 통과·불일치·미확인·의도한 제외를 구분하고, 수정 후 같은 시점·절단·조회 범위로 재검증한 뒤 임시 격리·선택을 원복한다.
