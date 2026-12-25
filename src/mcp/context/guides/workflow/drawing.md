# 도면 제작·검토(Layout·Detail)

Layout은 도면을 구성하는 시트이고, Detail View는 그 안에서 모델이나 도면의 특정 범위를 보여주는 창이다. Layout과 Named View는 설계의 일부다. 제목과 메타데이터에 내용과 역할을 압축하고, Layout의 description에는 검토 논점과 이슈를 요약한다. 동선·접합·공간 변화는 도면에 보이게 하고, 설명은 도면만으로 알 수 없는 결정과 미결 사항에 쓴다.

1. **시트 결정과 정리.** 검토할 질문, 도면 범위와 용지·축척을 정한다. `inspect_03-get_document_context` tool에 `sections=["layouts"]`를 지정해 기존 Layout을 찾는다. 시트를 열어 대상·안·도면 종류·범위를 보고 Detail 속성에서 실제 축척을 확인한다. 맞는 시트를 재사용하고 중복 생성을 피한다. **한 Layout에는 한 도면**을 둔다. 더 이상 쓰지 않아 대체된 outdated Layout은 정리하되, 판단 근거가 된 기존 맥락 시트와 승인 완료된 유효 시트는 임의로 삭제하지 않는다. 저장 후 **현재 문서의 Layout 전체**를 출력한다. 확대도가 주변 동선·접합을 잘라내거나 안을 바꾼 이유가 다른 도면에서만 보이면, 근거 평면·단면·상부도 등 필요한 도면을 각각의 시트로 함께 제출한다.
   비교 시트에서 같은 지점을 찾기 어려우면, 판단을 가르는 관계를 비교 평면의 같은 위치에 같은 축척과 공통 그리드 또는 기준점으로 표시한다.
2. **수동 작도 전 Recipe 확인.** 현재 문서에 적용한 결과를 확인한다. 확인할 결과가 없고 Recipe ID를 모르면 `drawing_05-list_recipes` tool의 `recipes[].recipe_id`에서 고른다. `drawing_02-get_recipe` tool에 그 ID와 `field_groups=["scales","parameters"]`를 전달해 축척·레이어·출력 설정을 읽는다. `drawing_01-apply_style` tool에 같은 `recipe_id`와 `overwrite=false`를 전달하고 응답을 읽는다. 레이어·선종이 이미 맞으면 유지한다. 미호출과 적용 실패를 구분한다. 충돌한 정의와 기존 도면에 미치는 영향을 확인하고, 정의 교체를 결정한 경우에만 `overwrite=true`를 쓴다. 변경 상태가 미확정이면 문서 상태를 다시 확인하고 재호출 여부를 판단한다.
3. **문제가 생긴 곳에서 수정.**
   - **PlanSection으로 추출한 도면.** 모델에서 평·단면을 요구하면 `drawing_06-generate_plan_section` tool로 추출한다. 형상은 원본 모델에서, 단면 채움은 원본의 SectionStyle에서 고친 뒤 `Update`한다. `Update` 시 `section_width_source`(`source` vs `output_layer`)를 확인해 단면 절단선 선폭이 지나치게 가늘어지지 않게 한다. 추출 객체의 형상과 Properties는 직접 편집하지 않는다. 추출 위치만 어긋났다면 `Move`로 배치 원점을 맞춘다.
   - **직접 작도한 도면.** 2D 도면의 본체와 설계선은 ModelSpace의 2D 원본에서 작도하고 Layout의 Detail로 보여준다. 복도 경계·개구 윤곽처럼 공간 형상을 결정하는 선과 공용 그리드는 ModelSpace 원본에 두고, 참조 파일(`Clipping_Sections.3dm` 등)의 그리드·기준선이 있으면 임의로 숨기지 않고 활용한다. 해당 시트의 제목·치수·주석과 그 지시선·기호는 PageSpace에 둔다. 선종·선폭·색은 프로젝트 Drawing Recipe의 레이어에서 ByLayer로 적용한다. 문의 여닫이 궤적을 파선으로 그릴 때는 호 하나에 해당 선종을 적용한다. 필요한 선 레이어를 추가하면 같은 정의를 레시피에도 반영한다. 대상의 이름과 분류는 객체 Name과 `context_01-get_policy` tool의 `policy="metadata"` 규약에 따라 기록한다.
   - **Layout과 Detail View 구성.** 도면 원본이 올바른데 시트에서 잘리거나 엉뚱한 곳이 보이면 Detail의 대상·시야·축척을 맞춘다. 모델의 절개 뷰를 보여줄 때는 해당 Named View를 Detail에 적용한다. 배치에만 쓰는 Detail 테두리와 출력 경계는 프로젝트의 비출력 레이어에 둔다.
4. **실제 출력에서 검토.** `capture_04-defined_view` tool로 제출할 Layout 전체를 캡처하고 각각 직접 연다. 수정한 시트는 다시 캡처한다. Detail의 대상과 PageSpace 객체를 조회해 도면 본체와 주석의 위치를 확인한다. 실제 전달 형식에서 한 Layout·한 도면, 중복 여부, 축척·표기·잘림, Recipe의 선 표현과 그리드 등 필요한 기준선을 확인한다. 추출 단면이 의도한 층과 부재를 지나는지 본다. A/B와 변경 근거를 도면만으로 판단할 수 있는지, 실제 접근·대기와 바닥·지형 접점이 읽히는지 해당 평면·단면·상부도에서 확인한다. 유효폭·경사를 도면에서 읽을 수 없으면 형상·치수로 보완하고 확인 전에는 미확인으로 둔다.

   모델 내부는 필요하면 3D View와 Clipping Plane에서 확인하고, 지정된 Named View도 활용한다. 도면에서 공간의 구성과 사용 관계를 읽을 때 [도면 분석 지침 원문](../fundamental/drawing-analysis.md)을 참고한다.

![빨간 X와 파란 메모가 표시된 A–A′ 종단면 Layout 예시](assets/layout-review.png)

종단면 한 장을 담은 Layout 예시다. 빨간 X와 파란 메모는 이 시트의 참고용 교정 표시이며, 새 도면 규칙이 아니다.
