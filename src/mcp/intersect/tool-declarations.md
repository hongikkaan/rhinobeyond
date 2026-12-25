## intersect

### intersect_01-find

닫힌 솔리드에서 양의 부피가 겹치는 쌍과 형상이 완전히 동일한 쌍을 각각 센다. 완전 중복 판정은 레이어와 메타데이터에 관계없다. assessment=incomplete여도 확인된 건수는 표시한다.

블록 내부를 검사하려면 RhinoCode에서 블록 인스턴스를 선택하고 BlockEditNew를 실행한다. inspect_02-get_objects tool을 scope=current, include_ids=true로 호출하고, 현재 편집 레벨의 직속 솔리드 작업 GUID만 object_ids에 전달한다. 하위 블록을 펼치지 않는다. 블록 편집기에서 intersect_02-resolve tool은 사용할 수 없다.

```ts
declare const tools: {
  mcp__rhino__intersect_01_find(args: {
    connection_id: string;
    // 서로 다른 최상위 객체 또는 편집 중인 블록의 직속 솔리드 작업 GUID 1..512개
    object_ids: string[];
    // true이면 배치 변환을 적용해 중첩 블록 구성원까지 검사.
    include_block?: boolean;
  }): Promise<JsonResult<{
    assessment?: "incomplete";
    // 미판정 검사에서 확인한 문서 길이 단위
    document_units?: string | null;
    duplicates?: {
      // 형상이 완전히 같은 객체 쌍의 수
      number?: Integer;
    };
    error_code?: string;
    intersections?: {
      // 완전 중복을 제외하고 양의 부피가 겹치는 객체 쌍의 수
      number?: Integer;
    };
    message?: string;
    // 미판정 검사에서 확인한 모델 길이 공차
    tolerance_model_units?: number | null;
    // 검사했으나 판정할 수 없던 쌍의 수
    unassessed_pairs?: Integer;
    // 검사할 수 없는 객체와 사유
    unsupported_objects?: Array<Record<string, unknown>> | null;
  }>>;
};
```

### intersect_02-resolve

같은 검사 범위의 간섭과 완전 중복을 한 쌍씩 검토한다. 미판정 쌍은 건너뛰고 검토가 끝날 때 건수를 알린다. 간섭은 왼쪽에 주변 상황, 오른쪽에 Isolate 후 두 객체를 다시 선택해 Zoom Selected와 축소 두 번을 적용한 모습을 보여준다. 완전 중복은 왼쪽 위 0, 아래 1의 레이어·메타데이터·소속과 오른쪽 이미지를 함께 보여준다. 잠금이나 숨김으로 격리할 수 없는 경우에는 가능한 범위의 캡처와 객체 정보로 비교한다. 완전 중복의 삭제 대상은 직접 선택한다. Scene이나 Holon이 직접 참조하는 객체는 참조처를 표시하고 삭제를 차단한다. 비교 시 실제 카메라와 선택이 바뀔 수 있다. 절삭한 쌍은 같은 응답의 `previous_result.recheck`에서 확인한다. 재검사를 확인하지 못하면 `previous_result`의 편집 증거와 응답의 오류를 확인한다.

```ts
// 배열은 최대 16개 조건을 모두 만족해야 한다. include·exclude는 각각 조건 하나다.
type MetadataFilter<T> = T[] | { include?: [T]; exclude?: [T] };
type IntersectionDirectReferences = {
  scenes?: Array<{ scene_id: string; name?: string }>;
  holons?: Array<{ holon_id: string; name?: string }>;
};
type RecheckedIntersectionMember = { handle: { object_id: string; path: string[] }; geometry_crc: Integer };
declare const tools: {
  mcp__rhino__intersect_02_resolve(args: {
    connection_id: string;
    // review_id와 함께 지정. overlap은 1·2에서 겹친 부분 절삭, duplicate는 0·1 중 선택한 객체 제거. skip은 두 객체 유지.
    choice?: 0 | 1 | 2 | "skip" | null;
    // true이면 중첩 블록 구성원도 비교하고 절삭 기준으로 사용한다. 블록 정의와 배치는 보존한다.
    include_block?: boolean;
    // 새 검토에만 서로 다른 최상위 객체 GUID 1..512개 지정.
    object_ids?: string[] | null;
    // choice 제출에 사용할 현재 비교 ID. 이미 처리된 ID는 재사용 불가.
    review_id?: string;
    // 새 검토의 UserDictionary 조건. 한 객체가 User Text와 UserDictionary 조건을 모두 충족해야 해당 쌍 표시.
    user_dictionary?: MetadataFilter<DictionaryTest> | null;
    // 새 검토의 객체 속성 User Text 조건. 중첩 블록은 정의 구성원 속성 기준.
    user_text?: TextTest[] | null;
  }): Promise<CallToolResult<{
    assessment?: "incomplete";
    direct_references?: IntersectionDirectReferences;
    // 미판정 검사에서 확인한 문서 길이 단위
    document_units?: string | null;
    error_code?: string;
    // 비교 또는 절삭 후 같은 쌍을 재검증하지 못했을 때의 근거
    failed_pairs?: Array<Record<string, unknown>> | null;
    message?: string;
    // 적용한 절삭의 동일 쌍을 재검사하지 못했을 때 현재 형상 확인 방법
    next_step_guide?: string;
    review_id?: string;
    image_file?: { path?: string; status?: string };
    previous_result?: {
      status?: "resolved" | "skipped" | "removed"; edited?: boolean; trim_id?: string; removed_id?: string;
      keep_id?: string; geometry_crc?: Integer;
      // 절삭 직후 같은 쌍의 확인된 판정. 최상위 overlap은 다음 검토 쌍에 대한 값이다.
      recheck?: {
        a: RecheckedIntersectionMember; b: RecheckedIntersectionMember;
        overlap: { status: "zero_volume" | "positive_volume"; volume_model_units3?: number; method?: string };
      };
    };
    pair_kind?: "overlap" | "duplicate";
    mutation_state?: string;
    requires_reconciliation?: boolean;
    geometry_change_possible?: boolean;
    objects?: Array<{
      number?: Integer; guid?: string; member_id?: string; handle?: { object_id: string; path: string[] };
      name?: string;
      layer?: string | null;
      blocks?: Array<{ instance_id: string; name?: string }>;
      groups?: Array<string | null>;
      direct_references?: IntersectionDirectReferences;
      attributes?: {
        user_strings?: {
          total_keys?: Integer;
          truncated?: boolean;
          values?: Record<string, unknown>;
        };
      };
      // 객체 속성과 형상의 UserDictionary를 구분
      user_dictionary?: Record<string, unknown>;
    }>;
    overlap?: { status?: string; volume_model_units3?: number; method?: string };
    regions?: Array<{ region_index?: Integer; bounds?: number[][]; centroid?: number[] | null; volume_model_units3?: number | null }>;
    warnings?: string[];
    skipped_pairs?: number;
    state?: "awaiting_choice" | "completed";
    status?: string;
    // 미판정 검사에서 확인한 모델 길이 공차
    tolerance_model_units?: number | null;
    // 검토 중 판정할 수 없어서 건너뛴 쌍의 수
    unassessed_pairs?: Integer;
    // 검사할 수 없는 객체와 사유
    unsupported_objects?: Array<Record<string, unknown>> | null;
  }>>;
};
```

**입력 제약**

```json
{
  "/user_dictionary/anyOf/0/anyOf/0": {"maxItems": 16},
  "/user_dictionary/anyOf/0/anyOf/0/items/properties/key": {"minLength": 1},
  "/user_dictionary/anyOf/0/anyOf/0/items/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/user_dictionary/anyOf/0/anyOf/1": {"minProperties": 1},
  "/user_dictionary/anyOf/0/anyOf/1/properties/include/items/properties/key": {"minLength": 1},
  "/user_dictionary/anyOf/0/anyOf/1/properties/include/items/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/user_dictionary/anyOf/0/anyOf/1/properties/exclude/items/properties/key": {"minLength": 1},
  "/user_dictionary/anyOf/0/anyOf/1/properties/exclude/items/properties/any_of": {"minItems": 1, "maxItems": 64}
}
```
