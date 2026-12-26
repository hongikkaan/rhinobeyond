# 화면 캡처와 뷰 조작

## 화면 캡처

`capture_04-defined_view tool(target_kind="named_view"|"layout", target="이름 또는 ID")`는 지정된 Named View 또는 Layout을 캡처한다. 목록은 inspect_03-get_document_context tool에서 조회한다. 같은 이름이 여러 개이면 오류이며 고유 ID로 구분한다. Named View는 저장된 카메라를 별도 화면에서 그린다. 기본 표시 모드는 Shaded이며 뷰 메뉴에 등록된 래스터 모드의 영문 이름·현지화 이름·GUID로 변경할 수 있다.

Layout은 실제 용지와 Detail을 인쇄 색·선 두께로 캡처하고 주변 작업창을 포함하지 않는다. 100%는 용지를 144 dpi로 표현한 크기다. 호출자는 픽셀이나 용지 비율을 계산하지 않는다. Layout의 표시 모드 강제 지정은 거절하며 Detail 축척과 문서 PrintDisplay를 바꾸지 않는다. 인쇄 가능한 가시 객체를 캡처하며 잠긴 객체도 가시성에 따라 포함한다. Layout 본체를 사용하므로 Detail의 카메라·투영 잠금·clipping 할당을 따로 편집하지 않는다. 숨김 등으로 출력할 내용이 없는 용지도 유효한 PNG다. scale_percent는 기본 75의 상한이며 정의된 뷰가 PNG 전달 한도를 넘으면 비율을 줄이고 경고한다. Named View는 저장된 카메라 프러스텀 종횡비를 보존하며, 분리 뷰포트 렌더 직전 프러스텀 종횡비를 비트맵과 일치시켜 왜곡을 방지한다. 인쇄 색·선폭·Detail 축척과 clipping은 해당 내용이 보이는 용지 이미지에서 확인한다.

`capture_03-current_view tool()`는 원본 모델 viewport를 사용해 표시 색과 화면 선 표현으로 캡처한다. 이 캡처는 문서와 앱의 PrintDisplay 설정을 유지한다. target_ids를 지정하면 실제 선택을 그 대상으로 바꾸고 Zoom Selected를 적용한다. isolate=true는 그 전에 Rhino 기본 Isolate를 실행한다. 실제 화면의 카메라·선택·격리는 캡처 후 유지되며 Unisolate로 native 격리를 해제한다. 잠긴 주변 객체는 Rhino Isolate의 기존 동작대로 남을 수 있다. optional display_mode도 실제 viewport에 적용한다. Layout에서 호출하면 모델 viewport 활성화 또는 정의된 Layout 캡처를 안내한다.

대상은 여러 ID를 받는다. target_kind는 ID의 종류(object/group/block/holon)를 뜻하며 geometry 허용 목록이 아니다. object와 block 경로는 같은 일반 Rhino 객체 식별을 사용하므로 curve/mesh/Brep/block/annotation을 따로 분기하지 않는다. group은 현재 멤버, holon은 현재 effective 멤버를 해석한다. 실제 선택·격리·확대는 기존 Holon focus와 공통 함수를 사용한다. 현재 선택 가능한 model-space 객체와 4096개 focus 한도, 명령·Undo 전환 보호를 유지한다. 숨김·잠금·Layout 객체·블록 정의 내부의 ID는 자동으로 수정하거나 잘못된 위치에서 선택하지 않는다.

캡처는 파일 저장과 화면 변경 결과를 구분한다. 정상 출력은 PNG MCP image와 image_file이며, 실제 화면을 변경한 요청은 view_change와 mutation_applied를 함께 반환한다. 이미지 캡처·검증·저장 실패가 이미 수행한 화면 변경을 되돌리지 않는다. native 완료가 불명확하면 mutation_applied=null/requires_reconciliation=true를 보존하고 자동 재시도하지 않는다. Isolate의 Undo/Unisolate 기록은 Rhino 명령이 관리하며 별도 geometry나 custom 격리 렌더러를 만들지 않는다.

labels는 기본 false이고 선택 시 최대 200개의 임시 pixel label을 그린다. depth는 1–8이다. Layout 요청에서 labels=true는 거절한다. 현재 화면과 정의된 뷰는 모델 뷰 왜곡을 막기 위해 임의 width/height 지정을 허용하지 않으며, 실제 뷰포트·저장 뷰·용지 종횡비를 그대로 유지한 채 scale_percent(1–100, 기본 75)로만 균일 배율 조정한다. PNG는 16 megapixels/4 MiB 한도다. 선택적 include_usage는 실제 출력 픽셀과 예시 token 추정이며 실제 모델 사용량이 아니다. 새 realtime 표시 모드를 시작하거나 렌더 완료를 기다리지 않는다.

검증된 PNG를 Plan artifact_dir/captures 또는 연결 소유 .rhinobeyond/tmp/python/<token>/captures에 저장한다. 상대 경로·bytes·SHA256·보존 수명을 반환하며 별도 저장 실패에도 이미지와 화면 변경 근거는 유지한다. 캡처 도구는 MCP readOnlyHint=false, destructiveHint=false다. inspect_03-get_document_context tool와 inspect_02-get_objects tool는 파일을 쓰지 않는다.

공개 get_rhino_viewport_image와 context의 include_image는 제거됐다. 내부 native 문서 관측과 기존 capture helper는 private 호출 계약을 유지한다. 새 캡처는 view_capture=1 capability와 문서 binding을 검증한다.

## 검사 타일

`capture_02-inspection` tool은 `inspection_capture=1`을 확인한 뒤 최대 16개 타일을 합성한다.
별도 viewport와 범위 제한 display conduit를 사용하며 live 카메라·선택·가시 상태를 수정하지 않는다.
필터의 culling 실행과 실제 비트맵 그리기에 적용된 표시 모드 ID를 확인할 수 없는 타일은 실패로 표시한다. 타일별 범위·적용 모드·카메라·오류를 돌려주며 일부 실패는 `complete=false`로 표시한다. 뷰 메뉴에 등록된 래스터 모드를 이름이나 GUID로 지정하며, 메뉴에 같은 이름이 여러 개이면 GUID로 선택한다. 전체 이미지는 16M 픽셀·PNG 4 MiB 이내다.
기본은 활성 모델뷰를 사용한다. `inspection_model_view=1`에서는 `model_view_id`로 기존 모델뷰를 지정해 활성 Layout·Detail을 바꾸지 않고 모델을 관찰한다. 문서·선택·가시성·Modified와 원본/활성 viewport·ActiveSpace가 전후 일치하지 않으면 이미지를 내보내지 않는다.
기존 tile별 GUID는 512개 한도를 유지한다. `inspection_shared_scope=1`에서는 최상위 `object_ids`에 기존 객체 조회와 같은 상한인 1..4096개를 한 번 전달해 모든 tile에 재사용한다. 공통 `[]`와 공통/개별 집합 혼용은 오류다. 전체 GUID·총수는 `shared_scope`에 한 번 반환하며, 성공 tile의 참조·개수와 요청 집합을 Python에서 대조한다. 요청 256 KiB·메타데이터 512 KiB 한도를 유지한다. 전체/부분 성공 표시는 실제 tile 상태와 일치해야 하며 정상 부분 이미지는 보존한다.
`current` 타일은 복제한 카메라 구도를 사용한다. 공통 또는 타일별 객체 GUID와 함께 `frame_objects: true`를 전달하면 분리된 viewport의 방향과 투영을 사용해 지정 객체의 결합 경계에 맞춘다.
공통 `object_ids`와 `views[i].object_ids`에는 일반 객체와 최상위 블록 배치의 GUID를 함께 지정할 수 있다. 프레이밍에는 중첩 배치를 포함한 월드 좌표 경계를 사용한다. 분리된 뷰에서 블록 멤버의 그리기를 선택된 최상위 배치에 귀속할 수 없으면 해당 타일을 `scope_filter_unverified`로 반환한다.

`inspection_editing_context=1`에서는 검증된 group/block 편집 상태의 캡처를 허용한다. 타일 사이 편집 대상과 마지막 문서 내용·현재 작업 멤버도 대조하며 변하면 이미지를 반환하지 않는다. 편집기로 숨겨진 바깥 객체를 자동으로 복원하지 않는다. 알 수 없는 편집기·명령 전환 중에는 거절한다.

## 모델 뷰 조작

`view_01-manipulate` tool은 활성 모델 뷰에서 카메라를 회전하거나 확대·축소한다. `expected_viewport_id`로 관찰한 뷰를 지정할 수 있다. 상대 조작의 적용을 확인할 수 없으면 `mutation_applied=null`과 `requires_reconciliation=true`를 반환한다. 다시 조작하기 전에 현재 뷰를 조회한다. [도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#view)
