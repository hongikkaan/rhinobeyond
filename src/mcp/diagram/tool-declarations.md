## diagram

### diagram_01-get

다이어그램의 등록 정보와 원본 유무 조회. 치수는 `dimensions`, 경로는 `paths` 그룹으로 요청한다.

```ts
type DiagramGroup = "dimensions" | "drawing" | "metadata" | "source" | "paths" | "audit" | "all";
type DiagramAsset = {
  asset_id: string;
  category?: string;
  product?: string;
  variant?: string;
  name?: string;
  file_available?: boolean;
  dimensions_mm?: { width?: number; depth?: number; height?: number };
};

declare const tools: {
  mcp__rhino__diagram_01_get(args: {
    connection_id: string;
    // diagram_02-list tool 또는 diagram_04-search tool의 ID를 그대로 사용.
    asset_id: string;
    field_groups?: DiagramGroup[] | null;
    include_ids?: boolean;
  }): Promise<JsonResult<{
    asset?: Omit<DiagramAsset, "asset_id"> & {
      // 라이브러리 기준 원본 상대 경로.
      file?: string;
      source?: Record<string, unknown>;
    };
    error_code?: string;
    message?: string;
    status?: string;
  }>>;
};
```

### diagram_02-list

등록된 2D 다이어그램 목록. asset_id는 상세 조회와 배치에 사용한다.

```ts
declare const tools: {
  mcp__rhino__diagram_02_list(args: {
    connection_id: string;
    // 분류 전체 일치, 대소문자 무시. 기본값은 전체.
    category?: string;
    field_groups?: DiagramGroup[] | null;
    // 1..50으로 보정. · 기본값 20
    limit?: Integer;
    // 다음 페이지에는 `next_offset` 사용. 기본값 0.
    offset?: Integer;
  }): Promise<JsonResult<{
    assets?: DiagramAsset[];
    error_code?: string;

    message?: string;
    next_offset?: Integer | null;
    total?: Integer;
  }>>;
};
```

### diagram_03-place

도면 라이브러리의 SVG·DWG·DXF를 Rhino 블록으로 배치한다. 결과는 `object_guid`와 `bounds`로 확인한다.

`space`를 반드시 지정한다. 지정 공간의 좌표·문서 단위를 그대로 쓰며 현재 탭을 목적지로 쓰거나 Detail을 통해 변환하지 않는다. 응답은 같은 객체 ID에서 확인한 `space`와 PageSpace의 `layout_id`를 반환한다.

```ts
declare const tools: {
  mcp__rhino__diagram_03_place(args: ConditionalInput<{
    connection_id: string;
    // 목록·검색이 반환한 asset_id.
    asset_id: string;
    // 월드 Z축 기준 각도. 기본값 0°.
    rotation_degrees?: number;
    // 양수인 균일 축척. PageSpace에서 1은 페이지 단위로 환산한 원래 크기. 기본값 1.
    scale?: number;
    // 삽입점 x·y·z는 지정 공간의 좌표와 문서 단위. 기본값은 원점.
    x?: number;
    y?: number;
    z?: number;
  } & PlacementDestination>): Promise<JsonResult<(({ status: "success"; object_guid: string } & PlacementDestination) |
    { status: "error"; object_guid?: string | null }) & {
    definition_created?: boolean;
    block_definition?: string | null;
    bounds?: Bounds | null;
    // 삽입·소속 미확인이고 더 구체적인 사유가 없으면 asset_placement_unconfirmed.
    error_code?: string;
    message?: string;
    // null이면 변경 적용 여부 미확인.
    mutation_applied?: boolean | null;
    // unknown·partial이면 문서에 변경이 남아 있을 수 있음.
    mutation_state?: string;
    // true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.
    requires_reconciliation?: boolean;
  }>>;
};
```

### diagram_04-search

등록된 2D 다이어그램을 키워드·분류·최대 치수로 검색한다. asset_id는 상세 조회와 배치에 사용한다.

```ts
declare const tools: {
  mcp__rhino__diagram_04_search(args: {
    connection_id: string;
    // 분류 전체 일치, 대소문자 무시. 기본값은 전체.
    category?: string;
    field_groups?: DiagramGroup[] | null;
    // 1..50으로 보정. · 기본값 10
    limit?: Integer;
    // 등록 치수는 추정치일 수 있다. 각 한계가 0 이하면 해당 치수 필터 해제.
    max_depth_mm?: number;
    max_height_mm?: number;
    max_width_mm?: number;
    // 다음 페이지에는 같은 필터와 `next_offset` 사용. 기본값 0.
    offset?: Integer;
    // 여러 검색어는 OR로 결합. 비워 두면 키워드 조건 없이 검색.
    query?: string;
  }): Promise<JsonResult<{
    assets?: DiagramAsset[];
    error_code?: string;
    message?: string;
    next_offset?: Integer | null;
    total?: Integer;
  }>>;
};
```
