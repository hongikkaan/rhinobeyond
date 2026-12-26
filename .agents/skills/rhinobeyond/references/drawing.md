# 도면 작도와 시트 구성

**도면이 말하게 한다.** 보는 사람이 어떤 공간·구축 관계를 도면만으로 직접 확인할 수 있어야 하는지 먼저 정한다. 공간 변화·동선은 가구·인체·행태·유효폭 치수를 함께 표현하고, 접합은 맞물리는 부재가 보이도록 단면을 자른다. 층간 관계·입체 간섭은 3D Iso 또는 Named View를 담은 `AGENT_Section` 시트를 PDF에 함께 포함해 평·단면과 교차로 읽히게 한다. 동그라미·구름선 바로 옆에 짧은 주석을 붙여 긴 설명이나 멀리 떨어진 범례 없이 판단 근거가 읽히게 하고, Layout의 description에 검토 논점·이슈를 요약한다(설명문은 도면만으로 알 수 없는 결정·미결 사항에 사용).

## 1. 시트 결정 · A4 최대화 · 정리

1. **용지·축척·재사용**: 검토 질문, 도면 범위와 **A4 기준**(`210×297 mm`, 도면 비례에 맞춰 가로·세로 선택, 권장 축척 `1:50`/`1:100`/`1:200`)을 정한다. `inspect_03-get_document_context` tool(`sections=["layouts"]`)로 기존 Layout과 Detail 실제 축척을 확인해 맞는 시트를 재사용한다.
2. **한 Layout = 한 도면**: 확대도가 주변 동선·접합을 잘라내거나 변경 근거가 다른 도면에 있으면 근거 평면·단면·상부도를 각각 별도 시트로 함께 제출한다. 비교 시트에서 같은 지점을 찾기 어려우면 같은 축척과 공통 그리드·기준점을 맞춘다.
3. **outdated 정리 vs 유효 시트 보존**: 대체돼 더 이상 쓰지 않는 outdated Layout과 그 시트 전용 Named View·Clipping Plane은 `drawing_09-manage_layout` tool로 정리하되, 판단 근거가 된 기존 맥락 시트와 승인 완료된 유효 시트는 임의로 삭제하지 않는다. 타 플랜 유효 시트가 공존하면 `drawing_07-export_layouts_pdf` tool 호출 시 `layout_names`/`layout_ids`로 이번 제출 시트만 골라 `raster_mode=true`로 묶어 출력한다.

### A4 시트 Detail 최대화 기준

![장식 바·구분선 없이 A4 시트에 도면 Detail을 최대화하고 우측 하단에 간결한 축척 바와 축척만 둔 기준 시트](../assets/sheet-layout-maximize.png)

- **이미지 열기 안내**: 현재 환경의 이미지 읽기 도구(Antigravity `read_file`, Codex `view_image`, 필요 시 Hermes `vision_analyze`)로 [`sheet-layout-maximize.png`](../assets/sheet-layout-maximize.png)를 열어 시트 비례와 여백 구성을 직접 확인한다.
- **텍스트 판정 루브릭 (시각·텍스트 공용 체크리스트)**:
  1. **Detail 영역 최대화**: A4 시트에서 도면 Detail 뷰포트가 불필요한 여백을 최소화하고 시트 면적 대부분(~80% 이상)을 채운다.
  2. **장식 띠·구분선 배제**: 상·하단의 두꺼운 제목 바, 수평 구분선, 장식 테두리, 불필요한 범례 상자를 넣지 않는다.
  3. **단일 시트 단일 도면**: 한 Layout에는 평·단·입면 또는 3D Iso 한 도면만 두어 판독성과 축척 일관성을 지킨다.
  4. **간결한 우측 하단 축척**: 우측 하단 여백에 짧은 축척 바(`0 1 2 m` 등)와 축척 표기(`1:75 (A4)` 등)만 깔끔히 배치한다(합격: 도면 최대화+장식선 없음+간결한 우하단 축척 / 불합격: 상·하단 띠·수평선·장문 텍스트·과소 Detail).

## 2. 도면 표현 2분류 & `SectionStyle` 해치

- **`PlanSection` · 2D 도면 → Drawing Recipe**: 문서에 프로젝트 Recipe가 아직 미적용이면 `drawing_05-list_recipes` tool(`recipes[].recipe_id`, 기본 A4 레시피)로 고른 뒤 `drawing_02-get_recipe` tool(`field_groups=["scales","parameters"]`)로 축척·레이어·출력 설정을 확인하고, `drawing_01-apply_style` tool(`overwrite=false`)을 먼저 호출해 응답(`print_display_review` 포함)을 확인한다. `Existing definitions differ`가 반환되면 보고된 속성 차이(색상·출력선폭·선종)를 확인해 **의도된 프로젝트/사용자 정의면 유지**하고, **구형 기본값일 때만 `overwrite=true`로 재적용**한다.
- **비-`PlanSection` 클리핑 · 3D Detail → `AGENT_Section`**: 클리핑·3D Detail 뷰에는 `AGENT_Section` 디스플레이 모드를 적용한다(`drawing_10-manage_detail` tool이 `clipping_plane_ids` 지정·`display_mode` 생략 시 자동 적용). 한 제출 묶음에서 두 표현 체계를 혼용하지 않는다.
- **커스텀 2D 해치 금지 (`SectionStyle` 프리셋 사용)**: 단면 해치가 비어 있을 때 2D 커스텀 해치를 직접 그리지 않는다. `context_01-get_policy` tool `policy="script_preset"`의 `preset:drawing/set_layer_section_style.cs`(Rhino 내장 `Solid`/`Hatch1`~`3`/`Dash`/`Grid`/`Grid60`/`Plus`/`Squares` 및 로컬에 설치한 `.pat` 자동 등록)로 원본 재질 레이어(`M::...`)의 `SectionStyle`을 설정한 뒤 `drawing_06-generate_plan_section` tool로 재추출한다.

## 3. 도면 3층 경계 · 실물 기반 시각 자료 원칙

- **실물 도면·캡처 기반 오버레이 전용**: Python(`PIL`/`matplotlib`/SVG) 자체 작도, Codex HTML `visualize` 위젯, Detail View 없이 PageSpace에 직접 그린 모의 2D 도식 상자는 금지한다. 모든 논의·검토·제출 시각 자료는 **`PlanSection` 추출 도면이나 Rhino 뷰포트 캡처(`capture_03`/`capture_04`)를 바탕으로 ModelSpace 또는 PageSpace에 오버레이 작도를 더해서만** 제작한다.
- **ModelSpace vs 오버레이 vs PageSpace**:
  - **ModelSpace**: 여러 시트에 공통 적용되는 2D 도면 본체, 복도·개구 윤곽, 전체 단면 절단선, 공용 그리드, 문 여닫이 궤적(호 1개에 파선 선종 적용). 선 레이어를 추가하면 Recipe 정의에도 반영하고 객체 분류는 `Name`과 `policy="metadata"`를 따른다.
  - **분석 오버레이**: 공간 성격·영역 중첩·쟁점을 드러내는 색 채움·파선·강조 표시는 원본 형상을 변형하지 않는 전용 레이어나 시트 오버레이로 표현한다.
  - **PageSpace**: 시트 전용 제목·치수·동그라미/마크업 바로 옆 짧은 인접 주석. 이미 다른 요소가 맡은 역할(예: 축간 그리드 치수와 중복되는 외곽 총치수)을 반복하지 않는다. Detail 테두리·출력 경계는 비출력 레이어에 둔다.
- **실물 치수 기입**: Linked Block이나 참조 그리드 위를 덧그려 치수용 가짜 커브를 만들지 말고, 실제 Block Instance·참조 객체를 Detail에 노출해 실물 객체에 치수를 기입한다.

## 4. `PlanSection` 추출 · 갱신 · 소스 역추적 & 검수

- **추출·배치·갱신**: `drawing_06-generate_plan_section` tool로 평면은 공용 그리드·플롯박스 정위치에, 단면은 평면 플롯박스 외부의 전용 단면·레벨 기준에 배치한다. `Update` 시 `section_width_source`(`source` vs `output_layer`)를 확인해 단면 절단선이 지나치게 가늘어지지 않게 한다. Invalid Brep 등으로 절단이 실패하면 우회하지 말고 `Cap`·면 재구축으로 원본 3D 솔리드를 수리한 뒤 다시 추출한다. 추출 객체 형상·Properties는 직접 편집하지 않고 위치만 어긋나면 `Move`로 원점을 맞춘다.
- **소스 역추적 & 참조 제어**: 추출 2D 선·해치의 3D 원본 부재는 `drawing_08-resolve_plan_section_sources` tool(또는 `PlanSectionSelectSources`)로 `ps:sources`를 역추적한다. `Clipping_Sections.3dm`·`grids.3dm`의 참조선은 원본을 고치지 않고 레이어/Detail 가시성으로만 제어하며, 교차 건물·인접 영역 정합을 입증하는 시트에서는 비교 대상 참조 모델의 기준선·단면 맥락을 일괄 비가시화해 숨기지 않고 함께 보이게 유지한다.
- **최종 출력·회귀·픽셀 검수**: Layout은 `capture_04-defined_view` tool로 먼저 확인한다. **최종** `drawing_07-export_layouts_pdf` tool 출력 직후(재출력 시 이전 검수·영수증은 무효) `judge_02-inspect_pdf` tool(`previous_pdf_path`에 직전 회차 PDF 지정, `receipt_path="<NN>/verify/pdf_receipt.json"`, `write_receipt=true`)을 실행해 A4 규격·여백·우하단 축척·주석 겹침과 시트 번호 밀림을 포함한 버전 간 흑화·벽체 소실 회귀를 전 매 스캔한다. 이어서 `review_queue`에 오른 300dpi 크롭과 시트 구성을 `capture_05-zoom_image` tool(120 dpi 합본 / 150 dpi `grid_overlay=true` → 의심 영역 300 dpi, 한 턴 고해상도 PNG 3장 미만) 및 이미지 읽기 도구로 직접 열어 한 Layout=한 도면, 플롯박스 내 수용 여부, 축척·선폭·인접 주석 가독성·바닥/지형 접점을 확정한다.
