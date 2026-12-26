# 라이브러리 관리 (Material · Construction · Drawing Recipe · Asset)

라이브러리 항목을 새로 추가·수정·갱신해야 할 때만 참조한다. 활성 라이브러리 경로는 각 조회 도구(`field_groups=["paths"]` 등) 또는 런타임 환경 변수(`RHINO_MCP_*_DIR`)로 확인하며, 레이어·메타데이터 배치 규약은 `context_01-get_policy` tool `policy="metadata"`(`layer_and_material_rules`)를 따른다.

## 1. 재질 (`material` · `model_04-list_materials`)

1. `model_04-list_materials` tool에 `field_groups=["paths"]`를 넣어 활성 라이브러리 폴더(`library_dir`)를 확인한다.
2. `<library_dir>/manifest.json` 파일(없으면 폴더 생성 후 UTF-8 BOM 없음으로 `{"materials": []}` 작성)의 `materials[]` 배열에 JSON 객체를 추가한다.
   - 필수 키: `material_id`(전체 배열에서 중복 금지), `name`, `category`, `ue_material_slot`(모두 비어 있지 않은 문자열; `material_id`와 `category`는 각각 Rhino 재질 레이어 `M::<category>::<material_id>`의 한 부분으로 쓸 수 있어야 함).
   - 렌더링 키: `base_color`(RGB 정수 3개 `0..255`), `metallic`·`roughness`·`opacity`(각각 숫자 `0..1`).
3. 저장 후 인덱스를 다시 읽도록 세션을 재연결한다.
   - beyond: `connect_04-disconnect` tool로 해제한 뒤 `connect_02-session` tool로 같은 문서에 다시 연결한다.
   - RhinoTerminal: `/exit` 후 `codex` 또는 `agy`를 다시 시작하고 같은 문서에 연결한다.
4. 재연결 후 `model_04-list_materials` tool의 `query`에 새 `material_id`를 넣어 등록을 확인한 뒤 `model_01-assign_material` tool로 지정한다.

## 2. 구법 (`construction_detail` · `research_01-get_construction_guidance`)

- `construction_detail` 메타데이터에는 `research_01-get_construction_guidance` tool의 라이브러리 등록명(`system_id`)만 기록하고 임의 문자열을 쓰지 않는다.
- 새 구법이 필요할 때는 활성 `RHINO_MCP_CONSTRUCTION_DIR/manifest.json`을 위 재질 절차와 동일하게 편집한 뒤 세션을 재연결해 `research_01-get_construction_guidance` tool(`field_groups=["rules"]`)로 확인한다.

## 3. 도면 레시피 (`drawing_recipe` · `drawing_05-list_recipes`)

- 작도·스타일 적용 전 `drawing_05-list_recipes` tool로 `recipes[].recipe_id`를 고르고 `drawing_02-get_recipe` tool(`field_groups=["scales","parameters"]`)로 축척·레이어를 확인한다.
- 프로젝트에서 새 선 레이어를 추가하거나 공통 출력 스타일을 바꿨으면 활성 `RHINO_MCP_DRAWING_RECIPE_DIR`의 해당 레시피 정의에도 반영하고 `drawing_01-apply_style` tool로 동기화한다.

## 4. 3D/도면 자산 (`asset` · `asset_04-register` · `asset_03-refresh`)

- 모델이나 도면에 필요한 가구·인체·소품 자산이 `asset_00-search_list` tool에 없으면 3DM을 준비해 **`asset_04-register` tool**로 등록한다(`asset_id`, `name`, `source_3dm`, `category`; 3DM 최대 100 MB·파생 메시 최대 250,000 삼각형). 등록 결과는 `asset_01-get` tool로 확인하고 `asset_02-place` tool로 배치한다(`ASSETS::ASSETS` 레이어 사용).
- 이미 등록된 자산 3DM을 수정해 저장했으면 **`asset_03-refresh` tool**(`asset_id`)로 치수·DXF/SVG 실루엣을 재발행해 열린 문서의 블록 정의가 갱신되게 한다.
