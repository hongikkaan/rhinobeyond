## research

### research_01-get_construction_guidance

구법 후보와 예비 부재 깊이를 조회한다. `field_groups`를 생략하면 요약을 반환한다. 구축 상세 이름, 부재 역할, 깊이, 재료 참조는 `rules`를 요청한다. 객체에 기록한 구법은 inspect_02-get_objects tool의 `fields: ["user_text"]`로 읽고 `filters.user_text`의 `construction_system` 값으로 찾는다. 읽어낸 값을 `system_id`에 전달해 같은 라이브러리 항목을 조회한다.

```ts
type ResearchGroup = "rules" | "narrative" | "source" | "metadata" | "audit" | "all";

declare const tools: {
  mcp__rhino__research_01_get_construction_guidance(args: {
    connection_id: string;
    // floor, wall, roof, foundation. 기본값은 전체.
    category?: string;
    field_groups?: ResearchGroup[] | null;
    // `load_kn` 산정에 참고할 용도별 활하중(kPa)과 재료 밀도(kg/m³)를 포함.
    include_reference_data?: boolean;
    // `Wood`, `Steel`, `Concrete`. `S355`는 `Steel`로 조회.
    material?: string;
    // 예: `glulam`, `longspan`, `bearing wall`.
    query?: string;
    // 양수면 경간 적합 여부와 권장 깊이 계산. 벽 구법에는 비지지 높이.
    span_m?: number;
    // `beam`, `truss`, `shell`, `frame`, `canopy`, `gridshell`, `membrane`, `highrise`.
    structure_type?: string;
    // 라이브러리 ID와 대소문자까지 일치하는 구법을 조회. 기본값은 전체.
    system_id?: string;
  }): Promise<JsonResult<{
    error_code?: string;
    message?: string;
    reference?: {
      live_loads_kpa: Record<string, number>;
      material_densities_kg_m3: Record<string, number>;
      egress_rules: Record<string, unknown>;
      notes: string;
    };
    source?: string;
    systems?: Array<{
      category?: string;
      construction_detail?: string;
      depth_guidance?: Array<{
        element?: string;
        rule?: string;
        suggested_depth_mm?: number;
      }>;
      elements?: Array<{ role: string; note?: string }>;
      // 경험칙의 경간 범위에 해당하는지 표시. 내력은 별도 검토.
      fits_span?: boolean;
      name?: string;
      // model_01-assign_material tool에 전달할 재료 ID 후보.
      render_material_ids?: string[];
      structural_material?: string;
      // 유형 조회와 model_01-assign_material tool의 construction_system으로 사용.
      system_id: string;
    }>;
    total?: Integer;
  }>>;
};
```

### research_02-get_typology_narrative

건축 유형 조회. 서사·선례·관련 구법은 `field_groups: ["narrative"]`로 요청한다.

```ts
declare const tools: {
  mcp__rhino__research_02_get_typology_narrative(args: {
    connection_id: string;
    // research_01-get_construction_guidance tool의 `system_id`.
    construction_system?: string;
    field_groups?: ResearchGroup[] | null;
    // 기본값 5
    limit?: Integer;
    // 예: `courtyard`, `skyscraper`, `timber hall`.
    query?: string;
    // research_01-get_construction_guidance tool과 같은 구조 유형.
    structure_type?: string;
  }): Promise<JsonResult<{
    entries?: Array<{
      era?: string;
      name?: string;
      narrative?: string;
      precedents?: Array<{ name?: string; place?: string; date?: string }>;
      region?: string;
      // research_01-get_construction_guidance tool의 `query`로 검색 가능.
      related_construction_systems?: string[];
      typology_id: string;
      urban_role?: string;
    }>;
    error_code?: string;
    message?: string;
    source?: string;
    // `limit` 적용 전 전체 일치 수.
    total?: Integer;
  }>>;
};
```

### research_03-search_details

건축 자료 출처의 제목·태그·형식 검색. URL과 이용 조건은 `field_groups: ["all"]`로 요청한다.

```ts
declare const tools: {
  mcp__rhino__research_03_search_details(args: {
    connection_id: string;
    field_groups?: ResearchGroup[] | null;
    // 빈 문자열로 출처 목록 조회. 검색 가능한 단어가 없으면 `invalid_query`.
    query?: string;
  }): Promise<CallToolResult<{
    error_code?: string;
    message?: string;
    scope?: string;
    sources?: Array<{
      access?: string;
      formats?: string[];
      generation_use?: string;
      matched_terms?: string[];
      redistribution?: string;
      source_id: string;
      tags?: string[];
      terms_url?: string | null;
      title?: string;
      url?: string;
    }>;
    status?: string;
  }>>;
};
```
