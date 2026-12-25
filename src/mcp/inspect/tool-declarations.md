## inspect

### inspect_01-analyze_nested_blocks

outline은 중첩 블록 구조를 조회한다. resolve-block은 경로 끝의 블록 인스턴스가 사용하는 공유 정의의 영향 범위와 참조·링크 제한을 조회한다. 후속 조회에 ID가 필요하면 include_ids=true를 지정한다.

```ts
declare const tools: {
  mcp__rhino__inspect_01_analyze_nested_blocks(args: {
    connection_id: string;
    mode: "outline" | "resolve-block";
    // outline은 최상위 객체 GUID 목록 ids 또는 최상위부터 이어지는 경로 path를 받는다. 둘 다 생략하면 scope=selected(기본)·viewport·document 중 사용.
    // depth 0..64(기본 64), max_items 1..5000(기본 200), max_bytes 2048..262144(기본 48000).
    // field_groups: summary(기본), objects, annotations, transforms. annotation_layer는 TextDot 레이어 필터. field_groups 생략 시 include_geometry·annotations로 상세 조회.
    // resolve-block의 options에는 최상위부터 대상 블록 인스턴스까지 GUID 1..65개를 담은 path만 지정.
    // 예를 들어 최상위 블록 A 안의 블록 B에 솔리드 C가 있으면 A·B·C는 각 객체 GUID다.
    // C의 outline 경로는 [A, B, C]다. field_groups=["objects"], include_ids=true로 경로를 조회한다.
    // inspect_02-get_objects tool의 hierarchy에서 C는 root_object_id=A, block_path_ids=[B, C]다.
    // intersect_02-resolve tool이 include_block=true 검토에서 C를 반환하면 handle은 {object_id: A, path: [B, C]}다.
    // C를 담은 블록 B의 정의 영향을 확인하려면 resolve-block에 path=[A, B]를 전달한다.
    options: Record<string, unknown>;
    // 생략하면 연결 문서 사용. 지정하면 일치하는 경로에서만 조회.
    expected_model_path?: string;
    include_ids?: boolean;
  }): Promise<JsonResult<{
    data?: {
      items?: Integer;
      depth_limited?: boolean;
      reason?: string | null;
      // resolve-block에서 확인한 조회 대상. 정의 배치 행렬은 행 우선 4×4 배열.
      definition?: string;
      definition_to_world?: number[];
      id?: string;
      name?: string | null;
      layer?: string | null;
      type?: string;
      document_object?: boolean;
      root_object_id?: string;
      block_path_ids?: string[];
      selectable_now?: boolean;
      candidate_count?: Integer;
      candidate_object_ids?: string[];
      candidates_truncated?: boolean;
      editor_owner_verified?: boolean;
      editing_permission?: string;
      definition_impact?: {
        // 영향 범위 계수 완료 여부와 반환 목록의 잘림 여부
        complete?: boolean;
        occurrence_count?: Integer | null;
        observed_occurrence_count?: Integer;
        affected_root_count?: Integer | null;
        observed_affected_root_count?: Integer;
        occurrences?: Array<Record<string, unknown>>;
        occurrences_truncated?: boolean;
        container_definitions?: Array<Record<string, unknown>>;
        container_definitions_truncated?: boolean;
        definition_is_reference?: boolean;
        update_type?: string;
        source_archive_present?: boolean;
        limits?: string[];
      };
      records?: Array<{
        definition?: string;
        // 배치 객체 또는 정의 구성원의 ID. 편집 가능한 문서 객체 ID는 inspect_02-get_objects tool로 확인.
        id?: string;
        kind?: "summary" | "occurrence" | "owner" | "note" | "note_target";
        name?: string | null;
        layer?: string | null;
        hidden?: boolean;
        locked?: boolean;
        // summary의 선택 범위 집계
        root_count?: Integer;
        names?: string[];
        names_truncated?: boolean;
        types?: Record<string, Integer>;
        // annotations의 소유 범위와 TextDot
        owner?: string;
        note_id?: string;
        member_types?: Record<string, Integer>;
        point_local?: [number, number, number];
        text?: string | null;
        text_limited?: boolean;
        // transforms의 행 우선 4×4 배열
        definition_to_world?: number[];
        geometry_to_world?: number[];
        // 최상위부터 이 객체까지의 GUID. 끝이 블록 인스턴스인 경로는 resolve-block의 options.path에 재사용.
        path?: string[];
        type?: string;
      }>;
      truncated?: boolean;
    };
    document?: {
      // 문서 길이 단위
      absolute_tolerance?: number;
      units?: string;
    };
    error_code?: string;
    message?: string;
    status?: string;
  }>>;
};
```

### inspect_02-get_objects

objects는 최상위 객체 행, hierarchy는 그룹·블록 계층, summary는 레이어·객체 유형·형상 유형별 개수를 반환한다. 다음 행 페이지에는 snapshot과 next_offset, 면 편집에는 최상위 객체 ID·geometry_crc·face_index를 사용한다.

활성 뷰나 Layout의 Detail은 화면 기준 범위에 영향을 주지만, 조회 대상은 모델 객체이며 해당 Layout의 PageSpace 객체는 포함하지 않는다.

```ts
type ObjectMetadata = { values?: Record<string, unknown>; total_keys?: Integer; truncated?: boolean };
type ObservedObject = {
  id?: string; name?: string; layer_path?: string; object_type?: string; geometry_kind?: string;
  visible?: boolean; selected?: boolean; hidden?: boolean; locked?: boolean;
  bounds?: Bounds | null; groups?: Array<Record<string, unknown>>; groups_truncated?: boolean; user_text?: ObjectMetadata;
  user_dictionary?: { attributes?: ObjectMetadata; geometry?: ObjectMetadata };
};
type Terms = { include?: string[]; exclude?: string[] };
type ObjectField = "id" | "name" | "layer_path" | "object_type" | "geometry_kind" | "geometry_crc"
  | "visible" | "selected" | "hidden" | "locked" | "bounds" | "groups" | "user_dictionary" | "user_text"
  | "geometry_valid" | "solid" | "manifold" | "volume" | "faces" | "face_count";
type TextKey = { key: string };
type TextState = { key: string; value_state: "missing" | "blank" | "populated" };
type DictionaryKey = { source: "attributes" | "geometry"; key: string };
type InspectMetadataFilter<T, K> = T[] | {
  include?: [T] | K[]; exclude?: [T] | K[];
  include_mode?: "any" | "all"; exclude_mode?: "any" | "all";
};

declare const tools: {
  mcp__rhino__inspect_02_get_objects(args: {
    connection_id: string;
    // 1..8, 루트=1(기본). 하위 깊이에는 recursive=true 필요.
    depth?: Integer;
    // 객체 GUID별 CRC. 면을 이어서 조회할 때 형상이 바뀌면 거부.
    expected_geometry_crcs?: Record<string, Integer> | null;
    // 생략하면 연결 문서 사용. 지정하면 일치하는 경로에서만 조회.
    expected_model_path?: string;
    // offset > 0이면 첫 페이지의 snapshot 필요
    expected_snapshot?: string;
    // 1..128. objects 모드에서 사용. · 기본값 128
    face_limit?: Integer;
    // 양수이면 scope=document, object_ids 및 객체별 expected_geometry_crcs 필요 · 기본값 0
    face_offset?: Integer;
    // 서로 다른 필드를 1개 이상 선택. geometry_valid, solid, manifold, volume, faces, face_count는 objects 전용. summary에서는 생략.
    fields?: ObjectField[] | null;
    // layer는 전체 경로 또는 GUID. group과 메타데이터의 키 존재 조건은 include·exclude 각각 1..64개다.
    // 한쪽에 2개 이상이면 해당 mode any(하나 이상) 또는 all(모두)이 필수이며 1개면 생략한다. exclude는 조건을 충족한 객체를 뺀다.
    // 기존 메타데이터 값 배열은 최대 16개 조건을 모두 검사한다. include·exclude의 값 비교는 각각 조건 하나를 받는다.
    filters?: {
      layer?: Terms; block?: Terms; material?: Terms; name?: Terms; object_type?: Terms;
      name_contains?: string; // 객체 이름의 부분 문자열. 256자 이하.
      group?: Terms & { include_mode?: "any" | "all"; exclude_mode?: "any" | "all" };
      // 키만 쓰면 값과 관계없이 존재를 확인한다. any_of는 공백까지 정확히 비교한다.
      // 예: [{key: "construction_detail", value_state: "populated"}]. missing은 키 없음, blank는 빈 문자열 또는 공백·탭·줄바꿈뿐, populated는 공백 아닌 문자가 있음.
      user_text?: InspectMetadataFilter<TextTest | TextState, TextKey>;
      // 속성 Floor 키 부재 예시는 exclude: [{source: "attributes", key: "Floor"}]. 빈값 비교에는 any_of: [""]를 붙인다.
      user_dictionary?: InspectMetadataFilter<DictionaryTest, DictionaryKey>;
    } | null;
    // 서로 다른 Rhino 그룹 GUID 1..64개. 현재 scope를 지정한 그룹의 멤버 합집합으로 제한한다. 숨김·잠금 멤버도 보려면 scope=document. object_ids와 함께 지정할 수 없다.
    group_ids?: string[] | null;
    // fields를 생략한 objects 모드에서 형상 상세를 포함. fields를 명시하면 그 목록 우선.
    include_geometry?: boolean;
    include_ids?: boolean;
    // current 전용. 활성 뷰포트 경계에 걸친 바운딩 박스 포함. 클리핑 평면과 픽셀 가림은 고려하지 않으며 selected와 동시 지정 불가.
    inside_window?: boolean;
    // 1..200 · 기본값 50
    limit?: Integer;
    // scope=document 전용. 서로 다른 최상위 객체 GUID 1..4096개. group_ids와 동시 지정 불가.
    object_ids?: string[] | null;
    // 0..100000, 기본 0
    offset?: Integer;
    // true이면 hierarchy로 조회하고 depth까지 블록·그룹 하위를 펼친다. summary와 함께 사용할 수 없다.
    recursive?: boolean;
    // objects는 최상위 객체의 필드와 형상 상세, hierarchy는 계층과 배치 경로, summary는 레이어·객체 유형·형상 유형별 전체·표시 개수. · 기본값 "objects"
    result_mode?: "objects" | "hierarchy" | "summary";
    // 기본값 "current". document는 숨김·잠금 포함. inside_viewport는 current 중 활성 뷰 또는 Detail과 경계 상자가 교차하는 객체.
    scope?: "current" | "document" | "inside_viewport";
    // current 전용. 화면 밖에서 선택된 객체도 포함. inside_window와 동시 지정 불가.
    selected?: boolean;
  }): Promise<JsonResult<{
    // 계층 하위의 관찰 상태는 각 children_state 참조
    complete?: boolean;
    editing?: { mode?: string; target?: unknown; stable?: boolean; warnings?: string[] };
    limitations?: string[];
    error_code?: string;
    matched_count?: Integer;
    message?: string;
    next_offset?: Integer | null;
    page_complete?: boolean; membership_complete?: boolean; depth_limited?: boolean; cycle_limited?: boolean;
    summary?: Array<{ layer_path?: string; object_type?: string; geometry_kind?: string; object_count?: Integer; visible_count?: Integer }>;
    nodes?: Array<ObservedObject & {
      number?: Integer; parent_number?: Integer | null; depth?: Integer; children_state?: string;
      // 배치 경로의 최상위 객체 GUID. 경로 ID는 include_ids=true로 요청.
      root_object_id?: string;
      // 최상위 아래에서 이 객체에 이르는 구성원 GUID. 최상위는 빈 배열.
      block_path_ids?: string[];
      document_object?: boolean; entity_kind?: string;
      // 전체 그룹 개수와 전체 포함 여부는 멤버십을 확인하지 못하면 null.
      member_count?: Integer | null; all_members_in_scope?: boolean | null;
      observed_member_count?: Integer; matched_member_count?: Integer; membership_complete?: boolean;
      geometry_crc?: Integer;
    }>;
    objects?: Array<ObservedObject & {
      face_count?: Integer;
      face_edit_supported?: boolean;
      geometry_valid?: boolean;
      solid?: boolean;
      manifold?: boolean;
      // 문서 길이 단위의 세제곱. null은 계산 실패.
      volume?: number | null;
      face_page?: {
        complete?: boolean;
        next_offset?: Integer | null;
        returned?: Integer;
      };
      faces?: Array<{
        // 기본 편집 조건만 확인한 값. 실제 편집 전에 형상 버전을 다시 검사.
        face_edit_supported?: boolean;
        // 같은 관찰의 id·geometry_crc와 묶어 model_03-edit_planar_faces tool의 edits 항목에 전달
        face_index?: Integer; planar?: boolean; normal?: XYZ | null; plane_origin?: XYZ | null; bounds?: Bounds | null;
      }>;
      faces_truncated?: boolean;
      // 면 편집과 후속 면 조회에 사용할 형상 버전
      geometry_crc?: number;
    }>;
    // 후속 행 조회의 expected_snapshot에 그대로 전달
    snapshot?: string;
    status?: string;
  }>>;
};
```

**입력 제약**

```json
{
  "/depth": {"minimum": 1, "maximum": 8},
  "/expected_geometry_crcs/anyOf/0": {"maxProperties": 4096},
  "/expected_geometry_crcs/anyOf/0/additionalProperties": {"minimum": 0, "maximum": 4294967295},
  "/expected_snapshot": {"pattern": "^(?:[0-9a-f]{64})?$"},
  "/face_limit": {"minimum": 1, "maximum": 128},
  "/face_offset": {"minimum": 0, "maximum": 100000},
  "/fields/anyOf/0": {"minItems": 1, "uniqueItems": true},
  "/filters/anyOf/0/properties/layer": {"minProperties": 1},
  "/filters/anyOf/0/properties/layer/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/layer/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/layer/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/layer/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/block": {"minProperties": 1},
  "/filters/anyOf/0/properties/block/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/block/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/block/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/block/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/material": {"minProperties": 1},
  "/filters/anyOf/0/properties/material/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/material/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/material/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/material/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/name": {"minProperties": 1},
  "/filters/anyOf/0/properties/name/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/name/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/name/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/name/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/object_type": {"minProperties": 1},
  "/filters/anyOf/0/properties/object_type/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/object_type/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/object_type/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/object_type/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/name_contains": {"maxLength": 256},
  "/filters/anyOf/0/properties/group": {"minProperties": 1, "allOf": [{"if": {"properties": {"include": {"minItems": 2}}, "required": ["include"]}, "then": {"required": ["include_mode"]}, "else": {"not": {"required": ["include_mode"]}}}, {"if": {"properties": {"exclude": {"minItems": 2}}, "required": ["exclude"]}, "then": {"required": ["exclude_mode"]}, "else": {"not": {"required": ["exclude_mode"]}}}]},
  "/filters/anyOf/0/properties/group/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/group/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/group/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/group/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/0": {"maxItems": 16},
  "/filters/anyOf/0/properties/user_text/anyOf/0/items/anyOf/0/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/0/items/anyOf/0/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_text/anyOf/0/items/anyOf/1/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/1": {"minProperties": 1, "allOf": [{"if": {"properties": {"include": {"minItems": 2}}, "required": ["include"]}, "then": {"required": ["include_mode"]}, "else": {"not": {"required": ["include_mode"]}}}, {"if": {"properties": {"exclude": {"minItems": 2}}, "required": ["exclude"]}, "then": {"required": ["exclude_mode"]}, "else": {"not": {"required": ["exclude_mode"]}}}]},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/include/anyOf/0/items/anyOf/0/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/include/anyOf/0/items/anyOf/0/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/include/anyOf/0/items/anyOf/1/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/include/anyOf/1": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/include/anyOf/1/items/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/exclude/anyOf/0/items/anyOf/0/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/exclude/anyOf/0/items/anyOf/0/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/exclude/anyOf/0/items/anyOf/1/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/exclude/anyOf/1": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_text/anyOf/1/properties/exclude/anyOf/1/items/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/0": {"maxItems": 16},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/0/items/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/0/items/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1": {"minProperties": 1, "allOf": [{"if": {"properties": {"include": {"minItems": 2}}, "required": ["include"]}, "then": {"required": ["include_mode"]}, "else": {"not": {"required": ["include_mode"]}}}, {"if": {"properties": {"exclude": {"minItems": 2}}, "required": ["exclude"]}, "then": {"required": ["exclude_mode"]}, "else": {"not": {"required": ["exclude_mode"]}}}]},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/include/anyOf/0/items/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/include/anyOf/0/items/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/include/anyOf/1": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/include/anyOf/1/items/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/exclude/anyOf/0/items/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/exclude/anyOf/0/items/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/exclude/anyOf/1": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1/properties/exclude/anyOf/1/items/properties/key": {"minLength": 1},
  "/group_ids/anyOf/0": {"minItems": 1, "maxItems": 64, "uniqueItems": true},
  "/limit": {"minimum": 1, "maximum": 200},
  "/object_ids/anyOf/0": {"minItems": 1, "maxItems": 4096, "uniqueItems": true},
  "/offset": {"minimum": 0, "maximum": 100000}
}
```

### inspect_03-get_document_context

연결 문서의 상태와 Named View·Layout·레이어 계층·표시 모드를 조회한다. Named View·Layout·표시 모드는 목록별 최대 128개이며 항상 ID를 반환한다.

```ts
declare const tools: {
  mcp__rhino__inspect_03_get_document_context(args: {
    connection_id: string;
    // editor 요청 시 공급자·명령·Undo 근거 포함
    include_editor_details?: boolean;
    // 뷰포트 등 선택적으로 ID를 반환하는 항목에 적용
    include_ids?: boolean;
    // 기본값: document, named_views, layouts, layer_tree, display_modes. []이면 조회 항목 없음.
    sections?: Array<"document" | "viewport" | "editor" | "viewports" | "named_views" | "layouts" | "layer_tree" | "display_modes"> | null;
  }): Promise<JsonResult<{
    document?: {
      // 문서 길이 단위
      absolute_tolerance?: number | null;
      // 라디안
      angle_tolerance?: number | null;
      layer_count?: number | null;
      modified?: boolean | null;
      object_count?: Integer | null;
      units?: string | null;
    };
    viewport?: Record<string, unknown> | null;
    viewports?: Array<Record<string, unknown>> | null;
    editor?: { mode?: string; target?: unknown; stable?: boolean; warnings?: string[]; evidence?: Record<string, unknown> };
    display_modes?: Array<{ id?: string; name?: string }> | null;
    error_code?: string;
    layer_tree?: string | null;
    layouts?: Array<{
      id?: string;
      name?: string;
    }> | null;
    message?: string;
    named_views?: Array<{
      id?: string;
      name?: string;
    }> | null;
    status?: string;
    warnings?: string[];
  }>>;
};
```
