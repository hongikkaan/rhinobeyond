## grasshopper

### grasshopper_01-get_logic

색인된 로직의 물리 컴포넌트·설명·메타데이터 조회. JSON 단독 항목은 메타데이터를 반환한다. 연결 관계와 실행 가능성은 별도 확인한다.

```ts
type GrasshopperGroup = "ports" | "definition" | "source" | "paths" | "audit" | "all";

declare const tools: {
  mcp__rhino__grasshopper_01_get_logic(args: {
    connection_id: string;
    // grasshopper_03-list_library tool의 `logic_names`에서 선택.
    logic_id: string;
    field_groups?: GrasshopperGroup[] | null;
    include_ids?: boolean;
  }): Promise<JsonResult<{
    all_descriptions?: string[];
    components?: Array<{
      category?: string;
      descriptions?: string[];
      name?: string;
    }>;
    // 로직 미등록 시 grasshopper_03-list_library tool로 이름 조회.
    error?: string;
    error_code?: string;
    file_name?: string;
    source?: string;
    message?: string;
    metadata?: Record<string, unknown>;
  }>>;
};
```

### grasshopper_02-list_capsules

등록 캡슐의 기능과 실행 감사 상태를 최대 50개 조회한다. capsule_id로 실행한다. 포트 이름과 타입은 `field_groups: ["ports"]`로 확인한다. 정의 파일의 존재와 실행 결과는 별도 확인한다.

```ts
type CapsulePort = {
  name?: string;
  // [] 접미사는 배열.
  type?: string;
  units?: string;
  description?: string;
};

declare const tools: {
  mcp__rhino__grasshopper_02_list_capsules(args: {
    connection_id: string;
    audited_only?: boolean;
    // analyze, generate, form_find, aggregate. 대소문자 구분 없음.
    capability?: string;
    field_groups?: GrasshopperGroup[] | null;
  }): Promise<JsonResult<{
    capsules?: Array<{
      audited?: boolean;
      capability?: string;
      // `audited: true`인 ID를 grasshopper_04-run_definition tool에 전달.
      capsule_id: string;
      definition_file?: string;
      // 포트 이름은 실행의 `inputs`·`outputs` 키. 입력은 `required: false`일 때만 선택.
      input_ports?: (CapsulePort & { required?: boolean })[];
      output_ports?: CapsulePort[];
      structure_type?: string | null;
      title?: string;
    }>;
    error_code?: string;
    message?: string;
    total?: Integer;
  }>>;
};
```

### grasshopper_03-list_library

색인된 로직 이름 목록. `logic_names`를 grasshopper_01-get_logic tool에 전달한다.

```ts
declare const tools: {
  mcp__rhino__grasshopper_03_list_library(args: {
    connection_id: string;
    // `paths` 또는 `all`로 라이브러리 경로 포함.
    field_groups?: GrasshopperGroup[] | null;
  }): Promise<JsonResult<{
    error_code?: string;
    library_dir?: string;
    logic_names?: string[];
    message?: string;
    total_entries?: Integer;
  }>>;
};
```

### grasshopper_04-run_definition

실행 감사를 통과한 캡슐을 Rhino에서 계산한다. 출력 포트를 확인한 뒤 정의에 따라 하나의 Undo 기록으로 형상을 베이크한다.

```ts
declare const tools: {
  mcp__rhino__grasshopper_04_run_definition(args: {
    connection_id: string;
    // grasshopper_02-list_capsules tool의 감사 통과 ID.
    capsule_id: string;
    // `ALMOND_IN_` 포트 이름과 `input_ports`의 타입·단위·필수 조건을 사용한다.
    inputs: Record<string, number | string | boolean | number[] | string[] | { guids: string[] }>;
    // 확률적 정의에만 정수 시드 사용
    seed?: Integer | null;
    // 솔버 시간 한도(초). 0 초과, 600 이하. · 기본값 60.0
    timeout_s?: number;
  }): Promise<JsonResult<{
    analysis_method?: string;
    // 미등록 ID 요청 시 반환. 감사 상태는 목록에서 확인.
    available_capsules?: string[];
    baked_guids?: string[];
    // 매니페스트 선언 기준: api/high, template/medium, rule_based/low
    confidence?: string;
    error?: unknown;
    error_code?: string;
    message?: string;
    // `unknown`이면 문서에 변경이 남을 수 있음.
    mutation_state?: "none" | "completed" | "rolled_back" | "unknown";
    // 값의 의미·타입·단위는 캡슐 포트 계약을 따름
    outputs?: Record<string, unknown>;
    // true 또는 응답 유실 시 `baked_guids`와 실제 문서 확인 후 재시도 판단.
    requires_reconciliation?: boolean;
    status?: string;
    // 입력 검증 실패 시 유효한 입력 포트 이름.
    valid_inputs?: string[];
    warnings?: string[];
  }>>;
};
```
