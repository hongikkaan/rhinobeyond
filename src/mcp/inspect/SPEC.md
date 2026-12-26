# 문서·객체·중첩 블록 조회

프로젝트 정보가 필요하면 `context_04-get_project_info` tool를 조회한다. project/document/named_views/layouts/layer_tree 항목은 한 번의 문서 관찰을 공유하고 project는 연결 문서와의 일치 여부를 제공하므로 같은 live 확인을 위해 `inspect_03-get_document_context` tool를 다시 호출하지 않는다. 현재 화면이 판단에 필요할 때 `capture_03-current_view` tool를 호출한다. beyond는 선택한 연결에서 같은 도구를 호출한다.

두 조회는 기존 Engine의 문서 binding·UI thread·호출 identity·native 완료 확인을 거친다. 파일 경로를 임의로 골라 다른 모델을 조회하는 기능은 없다.

문서 전용 MCP 서버와 외부 host가 안내하는 BASIC은 필요한 현황 조회, 관련 객체 조사, 수정 후보 검증 후 원본 교체 순서를 전달한다. beyond 클라이언트도 이 안내를 받는다.

고정 객체·블록 조회의 명시적 `status=error`는 `{result: JSON 문자열}` 봉투와 오류 상세를 보존하고 MCP `isError=true`로 반환한다. 정상 페이지의 `unknown`, `complete=false`, cursor는 관측 근거로 보존한다.

## 현재 상태

`inspect_03-get_document_context` tool는 document/viewport/editor/named_views/layouts/layer_tree/display_modes/viewports 중 요청한 항목만 수집한다.
sections를 생략하면 document/named_views/layouts/layer_tree/display_modes를 반환한다. 명시한 sections에 editor가 없으면 편집 상태를 조사하거나 출력하지 않는다. sections=[]는 status/warnings만 반환한다.

| 필드 | 내용 |
|---|---|
| `status`, `warnings` | 성공/오류와 확인하지 못한 값의 설명 |
| `document` | units, absolute_tolerance, angle_tolerance(라디안), modified, object_count, layer_count |
| `viewport` | 활성 viewport 이름/크기/표시 모드/투영/카메라; ID는 include_ids=true일 때 |
| `editor` | mode/target/stable/warnings; include_editor_details=true일 때 provider·명령·Undo 근거 추가 |
| `named_views`, `layouts` | 이름과 ID, 각각 최대 128개와 초과 경고; include_ids와 무관하게 ID 유지 |
| `layer_tree` | 삭제되지 않은 모든 레이어의 이름과 부모 계층; 깊이당 공백 두 칸; 비어 있으면 빈 문자열 |
| `display_modes` | Rhino View Display Mode Menu 순서대로 이름·ID·`description`을 반환. 내장 모드는 기본값 기준 용도와 현재 음영·면 경계선·곡선 설정을 구분한다. 사용자 정의 모드는 읽은 설정에 근거해 용도를 안내한다. 설정을 읽을 수 없으면 대표 뷰 확인을 안내한다. 최대 128개이며 초과하면 경고. ID 항상 유지 |
| `viewports` | 모델 viewport 목록; 선택 조회이며 일반 include_ids 정책 적용 |

표시 모드 목록을 요청하거나 캡처에서 모드를 선택할 때는 같은 문서 조회 응답 또는 캡처 직전의 기존 capability 응답에서 `display_mode_menu=1`을 확인한다. 이 값이 없으면 `unsupported_display_mode_menu` 오류를 반환한다. Named View의 기본 모드 Shaded 선택도 같은 기준을 적용한다. 현재 모드를 그대로 캡처하거나 Layout을 출력할 때는 해당 capability가 필요하지 않다.

문서 파일명·경로는 context_04-get_project_info tool에서 확인한다. 문서 객체 수는 정상·숨김·잠금·reference·light를 포함하며 삭제 객체·블록 정의 내부·grip은 제외한다. 레이어 수는 삭제 레이어를 제외한다. 실패한 관측은 null과 경고이며 가짜 0/빈 목록으로 바꾸지 않는다. 공개 context는 이미지를 받거나 파일을 쓰지 않는다.

선택 조회는 `inspect_02-get_objects tool(scope="current", selected=true)`로 통합한다. 기본은 문서 객체 목록이며, `result_mode="hierarchy"`로 그룹·블록을 요약하고 recursive와 depth로 내부를 펼친다. 부분 범위의 그룹은 전체 구성원과 조회에 포함된 구성원 수를 구분한다. 문서 객체 수와 계층 occurrence 수는 서로 다르다.

한 번의 객체 조회에서 같은 그룹의 구성원은 같은 편집 상태를 기준으로 읽는다. 같은 블록 정의를 여러 곳에 배치했으면 각 배치의 경로와 월드 좌표 범위를 따로 반환한다. 다음 조회와 캡처 전후의 모델 변경 검사는 문서를 새로 읽는다.

공개 조회는 context_sections>=2를 요구하고 native public_context=true로 요청한다. 기존 내부 native 호출은 문서 identity/capabilities, 필요한 compact editor, raw 선택 GUID 기본값을 유지한다. 이로써 연결 문서 검증과 Holon/Plan 역조회 계약을 보존한다.

연결을 시작할 때는 저장된 모델 경로와 문서 일련번호로 연결을 확인한다. 문서 속성·뷰·레이어·Worksession은 명시적으로 요청한 MCP 조회에서만 읽는다. 프로젝트 조회와 문서 조회는 같은 native 문서 관찰과 MCP의 문서 속성·목록 투영을 재사용한다.

Worksession 첨부의 조회·경로·경고 규칙은 [프로젝트 정보 계약](../context/SPEC.md#프로젝트-정보)을 따른다.

편집 대상은 명령 수나 선택에서 추측하지 않는다. 공용 `EditingContext.Observe`는 공식 plug-in 로드 상태와 실제 편집 provider 상태를 확인한다. 지원 adapter는 정확한 assembly identity/MVID/hash에 제한되며, 다른 버전·전환·대상 불명·UV/block 전용 공간은 unknown 또는 stable=false다.
현재 adapter 범위는 기본 BlockEdit 8.34.26223.11001과 BlockEditNew package 2.1.7이다.
미설치/미로드 provider는 강제로 로드하지 않는다. GroupEdit provider가 원본 영속 GUID를 보관하지 않으면 group_id는 null이고 원본 index/label/count만 표시한다. 새 Rhino/plugin 버전은 검증 없이 normal로 통과하지 않는다. native 명령·Undo/Redo 진행 중에도 전체 문서 저장·정합을 보류한다.

이 경로는 레이어·치수·geometry·Undo record를 생성하지 않는다. 현재 viewport가 보는 모든 객체를 계산하거나 단면·접합·치수의 정확성을 판정하지는 않는다.

## 일반 객체 범위·형상

`inspect_02-get_objects` tool은 고정 native 경로 get_rhino_objects로 조회한다. 최소 object_observation은 기본 조회 4, 속성 User Text에 대한 기존 값 조건 5, 이름 기반 include·exclude 조건 6, 메타데이터의 단일 값 include·exclude 조건 7이다. 키 존재 조건, User Text 빈 문자열 비교 및 명시적 user_text 출력은 9를 요구한다.
공개 scope는 current(기본), document, inside_viewport다. current는 화면 밖을 포함한 표시·비잠금 모델 객체이고 객체 및 상위 레이어 잠금을 제외한다. selected는 current에서 화면 밖의 선택도 포함한다. inside_viewport와 기존 current + inside_window=true는 활성 모델뷰 또는 Detail의 frustum과 world 경계 상자가 일부라도 교차하는 current 객체를 조회한다. 경계 상자 근사이며 픽셀 가림·클리핑 평면은 판정하지 않는다. selected와 뷰포트 조건은 서로 배타적이다. document는 숨김·잠금 객체를 포함하고 object_ids로 좁힐 수 있다. 각 scope에서 group_ids로 원하는 그룹을 지정할 수 있으며 object_ids와 혼용하지 않는다.
filters.layer는 레이어 전체 경로 또는 GUID, block은 배치가 직접 쓰는 블록 정의의 이름 또는 GUID를 문서 테이블에서 해석한다. 찾을 수 없거나 둘 이상인 참조는 문제가 된 값을 포함한 오류로 반환한다. name은 객체 이름 정확 일치, object_type은 Rhino 유형명이다. 각 include 목록은 한 값과 일치하면 통과하고 exclude 값은 모두 제외하며 문자열 비교는 대소문자를 구분하지 않는다. 서로 다른 조건은 함께 적용한다. name_contains는 이름의 부분 문자열을 찾는다.

object_observation 7에서 filters.group은 이름·GUID로 문서 그룹의 멤버십을 조회한다. 각 측의 단일 그룹은 모드 없이 지정하며 hierarchy의 시작점을 선택하는 group_ids는 기존 동작을 유지한다. object_observation 8부터 한쪽에 그룹을 2..64개 지정할 때 그쪽의 include_mode 또는 exclude_mode를 any나 all로 명시한다. include는 합집합(any)·교집합(all)에 속한 객체를 남기고, exclude는 해당 집합에 속한 객체를 제외한다. 단일·빈 측에는 모드를 지정할 수 없다. filters.material은 최상위 객체·블록 배치의 전면 실효 재질을 검사한다. RenderMaterial을 우선하고 없으면 Rhino가 해당 객체에 적용한 Material을 읽는다. 같은 재질에 연결된 두 테이블의 GUID와 이름을 허용하며 서로 다른 재질의 동명 참조는 오류로 반환한다. 재질 테이블·객체의 실효 재질 변경은 재질 조회 페이지의 snapshot에 반영된다.

user_text·user_dictionary는 기존 전체 일치 값 배열과 측별 단일 값 비교를 유지한다. 값 비교는 any_of를 쓰며 빈 문자열과 공백 한 칸은 서로 다른 값이다. User Text 값은 대소문자를 구분하며 UserDictionary는 지정한 source와 정확한 키의 자료형을 보존한다.

`filters.user_text`의 `{key, value_state}`는 native `object_observation` 10 이상에서 사용한다. `missing`은 키 없음, `blank`는 키가 있으나 값이 빈 문자열 또는 공백류뿐, `populated`는 공백이 아닌 문자가 있는 값이다. `value_state`는 같은 조건의 `any_of`와 함께 쓸 수 없고, 저장 위치와 원문을 바꾸지 않는다.
키 존재 조건에서는 user_text에 {key}, user_dictionary에 {source, key}를 지정한다. include·exclude의 각 측은 키 조건 1..64개를 받으며 2개 이상이면 해당 측의 mode를 any 또는 all로 명시한다. 한 키는 mode 없이 쓴다. include는 만족하는 객체를 남기고 exclude는 만족하는 객체를 뺀다. 예를 들어 속성 Floor 키가 없는 객체는 exclude: [{source: "attributes", key: "Floor"}], 길이 0의 Floor 값은 include: [{source: "attributes", key: "Floor", any_of: [""]}]로 찾는다. User Text 출력은 존재하는 빈 키를 user_text.values에 길이 0으로 표시한다.

객체 속성 User Text의 빈 문자열을 조회하거나 기록 결과를 확인할 때는 키의 존재 여부와 문자열 값을 따로 읽는다. Rhino 8 계열의 관리형 `ObjectAttributes.GetUserString(key)`는 실제 값이 `""`인 키와 없는 키 양쪽에서 null을 반환할 수 있고, `GetUserStrings()`의 결과에는 빈 값의 키가 빠질 수 있다. 이 두 결과만으로 키 부재를 판정하지 않는다. 표준 openNURBS의 `ON_Object::GetUserString`은 존재 여부를 반환하고 값은 별도로 전달한다. 조회 구현이나 라이브러리를 바꾸면 저장한 3DM을 다시 열어 키 없음, `""`, `" "`, 일반 문자열이 각각 구분되는지 확인한다. [McNeel의 User String 읽기 구현](https://github.com/mcneel/opennurbs/blob/eb92af3ba1806b0a34a99aba0d3bda83e3d46083/opennurbs_userdata.cpp#L858-L877)
fields, include_ids, include_geometry, limit, offset, expected_snapshot을 도구 인자로 지정한다. [필터·페이지·형상 상세 입력](object_inputs.py)
result_mode=objects는 문서 객체, summary는 레이어·유형 수량, hierarchy는 그룹·블록 계층이다. recursive=true는 hierarchy를 선택하고 그룹·블록을 함께 펼친다. 기본 false, depth는 1–8(최상위=1)이며 number/parent_number가 페이지를 가로지르는 부모 관계를 보존한다. 필터는 top-level 객체에 먼저 적용한다. 그룹 계층은 엄격한 멤버 포함 관계로 판정하며 겹치는 그룹·동일 멤버 그룹을 임의의 단일 부모에 배치하지 않는다. member_count, observed_member_count, matched_member_count와 all_members_in_scope를 구분한다. 확인할 수 없는 전체 개수는 null이다.
블록 내부는 root_object_id와 block_path_ids로 구분하고 document_object=false를 표시한다. bounds는 world 좌표, 나머지 metadata는 정의 객체 기준이며 effective occurrence visible/selected는 null이다. 문서 객체의 수정 ID와 혼동하지 않도록 hierarchy에서 geometry/face 상세 입력은 거절한다. 해당 상세는 objects 모드로 조회한다.
children_state는 leaf/collapsed/expanded/depth_limit/cycle/unavailable을 구분한다. complete는 페이지와 확인한 관계의 완전성이며 모든 자손 조사 완료를 뜻하지 않는다. page_complete와 membership_complete를 구분한다. 후속 페이지에는 응답의 `next_offset`과 `snapshot`을 `offset`, `expected_snapshot`으로 전달한다. 문서·형상·속성·그룹·Layer·블록 정의·편집기·선택·조회 조건 또는 inside_window 카메라가 바뀌면 observation_changed로 거절하고 처음부터 조회한다. 계층은 100000 occurrence 한도를 둔다.
검증된 BlockEditNew 바이너리는 현재 save-member 집합을 문서 객체와 대조해 작업 구성원을 읽는다. 최초 구성원 수나 visibility로 관계를 추측하지 않는다. editor_current_save_target은 편집기가 현재 저장할 테이블 슬롯이며 원본 persistent group GUID를 보장하지 않는다. 원본·상위 관계와 미지원 편집기의 소속은 incomplete로 남기고 Holon/Scene의 완전한 live 소유 관계로 대체하지 않는다. 편집 대상 조회와 Replace/Undo/save/cancel 검증은 별개이며, 고정 면·겹침 수정의 편집기 제한은 유지한다.
문서 가시성은 화면 픽셀·frustum·clipping·occlusion 판정과 구분한다.
UserDictionary는 기존 SharedUserDictionary만 읽으며, 사전을 생성하는 원본 getter를 호출하지 않는다.
다중 값 필터는 출력 잘림과 별개로 판정하고 필터 검사 예산 초과는 오류로 보고한다.
응답은 256 KiB를 넘지 않으며 기하 상세의 면·그룹·메타데이터 생략과 페이지를 명시한다. 공개 출력은 schema/model_path/document_units/tolerance_model_units를 생략한다. 부분 성공에서도 ID 선택과 관계·진단 근거를 분리해 include_ids를 지킨다.
요약은 필터된 전체 집합을 레이어·객체 유형·형상 종류로 집계하며, 선택한 필드만 계산한다.
명시적인 `fields=["id"]`는 기본 ID 생략보다 우선한다. 바깥 페이지는 객체/요약행, 각 객체의 `face_page`는 면 목록의 페이지다. 후속 면 조회는 명시 객체 집합과 원본 CRC를 요구한다.

### Rhino 요소별 메타데이터와 조회 범위

| 요소 | 3DM 저장 대상 | RhinoBeyond의 조회·필터 | 대상 지정·선택 |
| --- | --- | --- | --- |
| Layout | 페이지와 Detail의 문서 설정 | `inspect_03-get_document_context` tool의 `layouts`로 이름과 메인 뷰포트 GUID를 확인. Layout 자체의 사용자 메타데이터 조회·필터는 미지원. | `capture_04-defined_view` tool에 `target_kind="layout"`과 이름 또는 GUID를 지정. 용지 객체는 모델 객체 선택 범위 밖. |
| Named View | Named View 테이블의 이름·저장된 카메라 | 같은 도구의 `named_views`로 이름과 Named View GUID를 확인. Named View 자체의 사용자 메타데이터 조회·필터는 미지원. | `capture_04-defined_view` tool에 `target_kind="named_view"`와 이름 또는 GUID를 지정. 모델 객체 선택과 별개로 처리. |
| 클리핑 평면 | 문서의 클리핑 객체·속성과 형상. PlanSection의 로컬 `draft_plane`은 객체 속성의 UserDictionary와 호환용 User Text에 저장. | 적격한 최상위 클리핑 객체는 `inspect_02-get_objects` tool의 `filters.object_type.include=["ClipPlane"]`과 객체 메타데이터 조건으로 조회. | 관찰한 GUID는 `drawing_06-generate_plan_section` tool의 `clipping_ids`에 사용. 모델 객체 선택 기준도 적용. |
| 모델 객체 | 객체의 속성과 형상에 각각 Rhino UserDictionary와 User Text 저장 가능. | `inspect_02-get_objects` tool에서 `fields=["user_dictionary"]`로 기존 속성·형상 사전을 읽고 `filters.user_dictionary` 조건으로 좁힘. 객체 속성 User Text는 fields=["user_text"]와 filters.user_text로 조회·필터한다. 형상·문서 User Text는 이 필드의 범위 밖이다. | `selected=true`로 적격한 현재 선택을 조회. `capture_03-current_view` tool에 적격한 최상위 객체 GUID를 지정하면 실제 선택과 카메라 변경. |
| 레이어 | Layer 테이블의 레이어와 부모 계층. RhinoCommon은 레이어별 User Text API를 제공. | `layer_tree`로 이름과 계층을 확인하고 `filters.layer.include`로 전체 경로가 일치하는 객체를 조회. 레이어 사용자 메타데이터의 공개 조회·필터는 미지원. | 경로로 얻은 객체 GUID를 사용. 레이어 자체를 선택하는 공개 도구는 미지원. |
| 그룹 | Group 테이블의 그룹과 문서 객체의 그룹 소속. RhinoCommon은 그룹별 User Text API를 제공. | `result_mode="hierarchy"`의 그룹 행이나 객체의 `groups`에서 그룹을 확인하고 `group_ids`로 대상 그룹의 구성원을 조회. 그룹 사용자 메타데이터의 공개 조회·필터는 미지원. | `capture_03-current_view` tool에 `target_kind="group"`과 그룹 GUID를 지정하면 적격 구성원을 선택. |

오프라인에서 Layout·Named View 목록과 캡처 요청, 레이어 경로 및 그룹 구성원 조회, 단일·복수 UserDictionary 조건의 MCP 입력을 검사한다. 저장 대상의 근거는 RhinoCommon 및 현재 구현이다. 실제 `.3dm`을 저장하고 다시 연 뒤 ID·값·그룹 소속·객체 선택을 대조하는 검수는 남아 있다.

## 중첩 블록 분석

`inspect_01-analyze_nested_blocks tool(mode, options)`는 `outline`, `resolve-block` 두 모드만 제공한다.
입력·옵션 의미는 `tools/list`의 해당 도구 설명 전문과 schema를 따른다. 설명 원본은 [inspect 도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#inspect)에 있다.
runtime은 연결된 문서의 expected_model_path를 공급한다.
경로가 현재 문서와 다르면 계산 전에 거절한다.

등록과 입력 처리는 [tools.py](tools.py), 해당 Rhino 원본은 [native](native)에 있다. Bridge의 UI thread가 handler를 직접 호출하며 일반 스크립트 실행기·Roslyn·BeginUndoRecord를 거치지 않는다. 형상·속성·레이어·선택·뷰·modified·Undo를 보존한다.
응답은 status, document의 units·absolute_tolerance, data를 담으며 요청·반환은 각각 UTF-8 JSON 262,144 bytes 이내다.

outline은 summary를 기본으로 하며 field_groups로 objects/annotations/transforms를 선택한다.
명시적 include_geometry/annotations 옵션은 상세 조회를 유지한다. 상세 방문도 max_items로 제한하고 잘림 사유를 표시한다. unknown·미지원·잘림을 0이나 통과로 해석하지 않는다.

Python은 `capabilities.block_analysis=1`을 먼저 확인한다. 지원하지 않는 Bridge에는 분석 요청을 보내지 않는다.
Bridge의 알 수 없는 request type도 실행 없이 unsupported_request로 거절한다.
