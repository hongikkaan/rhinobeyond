## drawing

### drawing_01-apply_style

수동 2D 작도에 사용할 표준 D 레이어와 속성을 적용한다. 작도 전에 용도에 맞는 layer_path를 선택하고, 반환된 레이어에서 객체의 선종을 ByLayer로 사용한다. D::PlanSection은 별도다. 다른 레시피를 지정한 경우에는 layer_path를 생략한다. print_display_review가 있으면 현재 연결과 일치하는 RhinoCode에서 Document 범위의 Model·Layout 인쇄 표시를 확인하고 필요할 때 macro를 실행한다.

```ts
declare const tools: {
  mcp__rhino__drawing_01_apply_style(args: {
    connection_id: string;
    layer_path?: "D::Section" | "D::Elev" | "D::Line" | "D::Line::Hidden" | "D::Line::Axis" | "D::Dim" | "D::Annotation" | "D::Note" | "D::Symbol" | "D::Hatch";
    // true로 표준 D 기존 정의 덮어쓰기. 생략하면 표준 D는 보존하고 다른 레이어는 덮어쓴다.
    overwrite?: boolean;
    recipe_id?: string;  // 기본 standard_d
  }): Promise<JsonResult<{
    error_code?: string;
    layers?: Array<{
      linetype?: string;
      // inspect_02-get_objects tool의 filters.layer.include에 재사용 가능.
      path?: string;
      plot_weight_mm?: number;
      role?: string;
    }>;
    message?: string;
    // unknown·partial이면 문서에 변경이 남아 있을 수 있음.
    mutation_state?: string;
    // true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.
    requires_reconciliation?: boolean;
    print_display_review?: { macro: string };  // 연결 모델의 Document PrintDisplay 확인이 필요할 때 반환
    status?: string;
  }>>;
};
```

### drawing_02-get_recipe

도면 스타일 레시피 조회. field_groups=["scales","parameters"]로 권장 축척·레이어·출력 설정을 확인한 뒤 같은 recipe_id를 drawing_01-apply_style tool에 전달한다.

```ts
type RecipeFieldGroup = "scales" | "parameters" | "source" | "audit" | "all";
type RecipeSummary = { name?: string | null; description?: string | null; recommended_scales?: string[] };
type RecipeFields = {
  scales?: unknown;
  layers?: Record<string, unknown>[];
  output?: Record<string, unknown>;
  linework?: unknown; hatches?: unknown; style?: unknown; parameters?: unknown;
  views?: unknown; layout?: unknown; annotations?: unknown; display?: unknown; units?: unknown;
  review_preparation?: unknown;
  source?: unknown; references?: unknown; license?: unknown;
  created_at?: unknown; updated_at?: unknown;
};

declare const tools: {
  mcp__rhino__drawing_02_get_recipe(args: {
    connection_id: string;
    // 이미 확인한 레시피 ID 또는 drawing_05-list_recipes tool의 recipe_id.
    recipe_id: string;
    field_groups?: RecipeFieldGroup[];
  }): Promise<JsonResult<{
    error_code?: string;
    message?: string;
    recipe?: RecipeSummary & RecipeFields & {
      projection?: { type?: string } & Record<string, unknown>;
    };
    status?: string;
  }>>;
};
```

### drawing_04-import_hatches

등록된 PAT의 패턴 정의를 가져오고 이름 목록을 반환한다. 같은 이름이 이미 있으면 기존 정의를 재사용한다.

```ts
declare const tools: {
  mcp__rhino__drawing_04_import_hatches(args: {
    connection_id: string;
    asset_id: string;
  }): Promise<JsonResult<{
    error_code?: string;
    message?: string;
    patterns?: string[];
    status?: string;
  }>>;
};
```

### drawing_05-list_recipes

로드된 도면 스타일 레시피 목록. recipe_id는 drawing_02-get_recipe tool과 drawing_01-apply_style tool에서 사용.

```ts
declare const tools: {
  mcp__rhino__drawing_05_list_recipes(args: {
    connection_id: string;
    field_groups?: RecipeFieldGroup[];
  }): Promise<JsonResult<{
    error_code?: string;
    message?: string;
    recipes?: (RecipeSummary & RecipeFields & { recipe_id: string; projection?: string | null })[];
  }>>;
};
```

### drawing_06-generate_plan_section

클리핑 평면에서 도면을 생성·갱신·이동한다. Update는 기존 위치와 저장된 첨부 형상 설정을 사용한다. Create의 기본 범위는 활성 모델이다. include_attachments로 범위를 바꿀 수 있다. Move는 원점만 바꾼다. points는 클리핑 GUID별 문서 단위 절대 좌표다. 일부 클리핑만 끝날 수 있으므로 cuts와 unconfirmed_clipping_ids를 확인한다. Move에서는 모든 클리핑의 새 원점을 지정한다.

```ts
type DrawingRecovery = {
  attempts?: Array<{ target?: string; action?: string; error?: string; status?: string }>;
  mutation_state?: string; requires_reconciliation?: boolean; tracked_changes_restored?: boolean;
};

type DrawingPoint = [number, number] | [number, number, number];
type PlanSectionStyle = {
  near_width?: number;  // 기본 0.09 mm
  far_width?: number;   // 기본 0.04 mm, near_width 이하
  near_dark?: number;   // 기본 80%
  far_dark?: number;    // 기본 45%, near_dark 이하
  hatch?: boolean;     // 기본 true, 원본 채움·형상에 따라 생성
  small_details?: boolean;
  section_width_source?: "source" | "output_layer";  // 기본 source, 원본 또는 D::PlanSection::Section 선폭
};

declare const tools: {
  mcp__rhino__drawing_06_generate_plan_section(args: {
    connection_id: string;
    // 활성 모델 또는 Worksession 첨부 파일의 클리핑 평면 GUID. 최소 1개, 중복은 한 번만 처리.
    clipping_ids: string[];
  } & (
    | { operation: "Create"; points?: Record<string, DrawingPoint>; include_attachments?: boolean } & PlanSectionStyle
    | { operation: "Update"; points?: never; include_attachments?: boolean } & PlanSectionStyle
    | { operation: "Move"; points: Record<string, DrawingPoint>; include_attachments?: never }
  )): Promise<JsonResult<{
    error_code?: string;
    message?: string;
    mutation_state?: string;
    requires_reconciliation?: boolean;
    completed?: Integer;
    requested?: Integer;  // 중복을 제외한 클리핑 수
    stop_reason?: "deadline" | "user";
    cuts?: {
      cleanup_error?: string;
      clipping_id?: string;
      // 원점과 축으로 표현한 실제 배치 평면
      draw_plane?: { origin: [number, number, number]; xaxis: [number, number, number]; yaxis: [number, number, number] };
      error?: string;
      // Create·Update에서 실제 계산에 사용한 추출 조건
      extraction?: {
        // Worksession 첨부 형상을 계산 범위에 허용했는지 표시
        include_attachments?: boolean;
        include_hidden?: boolean;
        include_locked?: boolean;
        // 계산에 사용한 원본 레이어 전체 경로
        layers?: string[];
        source_object_count?: Integer;
      };
      // 변경 후 최종 결과 미확인 시 unknown
      mutation_state?: string;
      name?: string | null;
      // 생성·갱신·이동에서 관찰한 객체 GUID. unconfirmed이면 최종 문서에 남았는지 대조 필요
      object_ids?: string[];
      // 추적한 변경에 대한 보상 결과. 성공해도 원자적 롤백은 보장되지 않음.
      recovery?: DrawingRecovery;
      // 계산 단계와 제외·정리한 형상에 대한 기록
      report?: Record<string, unknown>;
      status?: "completed" | "failed" | "skipped" | "cancelled" | "not_started" | "unconfirmed";
    }[];
    // timeout은 120초 취소 요청 뒤 중단·정리가 확인된 경우.
    status?: "success" | "partial" | "cancelled" | "timeout" | "error";
    // 최종 변경 상태를 확인할 수 없는 클리핑 GUID
    unconfirmed_clipping_ids?: string[];
  }>>;
};
```

**입력 제약**

```json
{
  "/clipping_ids": {"minItems": 1}
}
```
