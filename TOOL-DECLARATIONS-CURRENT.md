# 현행 툴 선언

이 문서는 공개 도구의 단일 원본이다. beyond는 도구 83개, RhinoTerminal은 연결 관리 도구 5개를 제외한 78개를 제공한다. RhinoTerminal은 현재 문서에 연결되어 있어 `connection_id`를 받지 않는다. 실제 두 경로의 스키마는 [런타임 선언 스냅샷](tests/integration/tool_catalogs.md)에서 확인한다. [원본 편집·생성 절차](tests/README.md#공개-선언-편집과-생성)를 따른다.

`connection_id`는 `connect_02-session` 또는 `connect_03-start_session`에서 받는다. 이 인자를 받는 도구에는 다음 공통 입력 제약이 적용된다.

```json
{"pattern":"^[0-9a-f]{32}$","minLength":32,"maxLength":32}
```

`Integer`는 정수다. `CallToolResult<T>`는 `structuredContent`에 JSON 객체 `T`를 반환한다. 이미지나 파일 콘텐츠는 별도로 전달한다. `ConditionalInput<T>`는 검증 분기를 유지하면서 전체 인자를 최상위에 표시한다.

Antigravity 응답 모드는 beyond와 문서 전용 연결 모두에서 같은 JSON 객체를 text 콘텐츠에도 한 번 제공한다. 다른 클라이언트의 구조화 응답 모드는 이 중복 text를 제공하지 않는다. 첨부 콘텐츠와 실패의 `isError` 표시는 두 모드에서 유지한다.

## 공통 타입

```ts
type XYZ = [number, number, number];

type Bounds = { min: XYZ; max: XYZ };

type TextTest = { key: string; any_of: string[] };

type DictionaryTest = { source: "attributes" | "geometry"; key: string; any_of: Array<string | boolean | number> };

type PlacementDestination = { space: "ModelSpace"; layout_id?: never } | {
  space: "PageSpace";
  // PageSpace에서만 필수인 Layout MainViewport GUID. Detail ID는 사용하지 않는다.
  layout_id: string;
};

type StructuralRole = "column" | "beam" | "frame" | "support" | "floor" | "wall" | "roof" | "foundation";

type PolicyName = "basic" | "metadata" | "about-rhino" | "script_preset" | "rhinocode";

type RegionPreset = "full" | "top_left" | "top_right" | "bottom_left" | "bottom_right" | "center";

type CaptureZoomRegion =
  | { crop_box: [number, number, number, number]; region?: never; label?: string }
  | { region: RegionPreset; crop_box?: never; label?: string };

type AnalysisConnections = "rigid" | "simple";

type AnalysisDesignBasis = "en1990" | "unfactored";

type AnalysisEngine = "auto" | "native" | "karamba";

type AnalysisFabrication = "cold_formed" | "hot_finished";

type AnalysisMaterial = "Steel" | "S235" | "S355" | "Concrete" | "C30/37" | "Wood" | "Timber" | "C24" | "Aluminium" | "Aluminum" | "AlMgSi";

type AnalysisStability = "auto" | "off";

type AnalysisUlsCombination = "6.10" | "6.10ab";

type AnalysisStructureType = "beam" | "frame" | "truss" | "shell" | "canopy" | "gridshell" | "membrane" | "highrise";

type AnalysisColorBy = "displacement" | "utilization";

type AnalysisView = "deflection" | "buckling";

type EgressOccupancy = "business" | "assembly_unconcentrated" | "classroom" | "residential" | "mercantile" | "storage";
```

## connect

### connect_01-list_up

열린 Rhino 문서와 연결 상태를 조회한다. 이미 작업 문서의 유효한 connection_id가 있으면 매 턴 다시 호출하지 않고 그대로 재사용한다. available이면 host_id와 model_path로 connect_02-session tool에 연결을 요청한다. ready이면 connection_id로 바로 작업한다.

```ts
declare const tools: {
  mcp__rhino__connect_01_list_up(args: Record<string, never>): Promise<CallToolResult<{
    targets: Array<{
      // recovering·unconfirmed이면 이전 실행 결과부터 확인한다.
      state: string;
      model_path?: string;
      host_id?: string;
      connection_id?: string;
      reason?: string;
      owner_client?: string;
      owner_pid?: Integer;
      owner_busy?: boolean;
      owner_idle_seconds?: number;
      takeover_eligible?: boolean;
    }>;
  }>>;
};
```

### connect_02-session

connect_01-list_up tool에서 고른 문서의 host_id와 model_path로 연결한다. 같은 문서에 이미 연결되어 있으면 기존 connection_id를 반환한다. 대상이 유휴 상태의 `in_use`(`owner_busy=false`)일 때 `takeover=true`로 안전하게 인계받을 수 있다(작업 중 `owner_busy=true`는 거부).

```ts
type ConnectedSession = {
  connection_id: string;
  state: "ready" | "recovering" | "unconfirmed";
  reason?: string;
};

declare const tools: {
  mcp__rhino__connect_02_session(args: {
    host_id: string;
    model_path: string;
    // true면 다른 클라이언트가 유휴(owner_busy=false) 점유 중일 때 안전하게 인계받는다(작업 중이면 거부). · 기본값 false
    takeover?: boolean;
  }): Promise<CallToolResult<ConnectedSession>>;
};
```

### connect_03-start_session

저장된 .3dm을 새 Rhino 창에서 연다. 시작을 기다리는 중이면 같은 경로와 request_id로 조회한다. 독립 실행이 거부되면 Rhino에서 파일을 직접 연 뒤 connect_01-list_up tool과 connect_02-session tool로 연결한다.

```ts
declare const tools: {
  mcp__rhino__connect_03_start_session(args: {
    // 로컬 .3dm 파일의 절대 경로.
    model_path: string;
    // 새 창을 열 때마다 정하는 1~128자 고유 문자열.
    request_id: string;
  }): Promise<CallToolResult<ConnectedSession>>;
};
```

**입력 제약**

```json
{
  "/request_id": {"minLength": 1, "maxLength": 128}
}
```

### connect_04-disconnect

연결 슬롯을 해제하고 Rhino 문서는 열어 둔다. 실행 중인 호출이 끝나야 해제할 수 있다.

```ts
declare const tools: {
  mcp__rhino__connect_04_disconnect(args: {
    connection_id: string;
  }): Promise<CallToolResult<{
    released: true;
    // 연결은 해제됐지만 내부 정리 중 오류가 생긴 경우.
    reason?: string;
  }>>;
};
```

### connect_05-close_session

Rhino 문서를 저장한 뒤 해당 Rhino 창을 닫는다. 같은 connection_id와 request_id로 다시 호출하면 이전 결과를 조회한다.

```ts
declare const tools: {
  mcp__rhino__connect_05_close_session(args: {
    connection_id: string;
    // 종료 요청마다 새로 정하는 1~128자 문자열.
    request_id: string;
  }): Promise<CallToolResult<{
    // completed이면 저장, Rhino 종료, 연결 해제가 모두 끝났다.
    // unconfirmed이면 먼저 같은 connection_id·request_id로 결과를 조회한다. 팝업이나 종료의 증거는 아니다. 시험 Worksession의 저장 팝업은 저장소 루트 tests/README.md#worksession-종료-확인 절차를 따른다.
    status: "completed" | "closing" | "rejected" | "save_failed" | "unconfirmed";
    reason?: string;
    // 저장 결과가 불확실할 때 script_03-get_execution tool에 전달할 request_id.
    save_request_id?: string;
  }>>;
};
```

**입력 제약**

```json
{
  "/request_id": {"minLength": 1, "maxLength": 128}
}
```

## context

### context_01-get_policy

Rhino 기술 자료를 조회한다. `basic`(기본값)은 공개 도구명(`beyond`는 `connect_*` 포함)·한줄 요약(`tools_summary`)과 자료 목록, `metadata`는 메타데이터 키·저장 위치·값 형식·레이어/재질 규칙, `about-rhino`는 Rhino의 Group·Block·편집 맥락과 작업 활용, `script_preset`은 작업 유형별 검증된 RhinoCode 스크립트 프리셋과 입력 규격, `rhinocode`는 RhinoCode 코드·커맨드 실행·RhinoCommon/rhinoscriptsyntax 참고 지침이다.

단일 조회(`policy`) 또는 일괄 조회(`policies`, `1`개 이상) 중 하나만 지정한다(둘 다 생략하면 `policy="basic"`). 원문 또는 구조화 JSON과 `source_refs`·`guide_version`을 반환한다.

```ts
type SourceRef = { path: string; sha256: string };
type PolicyContent =
  | {
      selected_policy: "basic";
      available_policies: Record<PolicyName, string>;
      tools: string[];
      tools_summary: Record<string, string>;
    }
  | { selected_policy: "metadata"; policy: Record<string, unknown>; source_refs: SourceRef[] }
  | { selected_policy: "about-rhino"; text: string; source_refs: SourceRef[] }
  | { selected_policy: "script_preset"; text: string; source_refs: SourceRef[] }
  | { selected_policy: "rhinocode"; text: string; source_refs: SourceRef[] };

declare const tools: {
  mcp__rhino__context_01_get_policy(args: ConditionalInput<
    | { policy?: PolicyName; policies?: never }
    | { policies: PolicyName[]; policy?: never }
  >): Promise<CallToolResult<
    | ({ guide_version: string } & PolicyContent)
    | {
        guide_version: string;
        selected_policies: PolicyName[];
        policies: Partial<Record<PolicyName, PolicyContent>>;
      }
    | { status: "error"; error_code: "invalid_arguments"; message: string }
  >>;
};
```

**입력 제약**

```json
{
  "/policies": {"minItems": 1}
}
```

### context_04-get_project_info

연결한 문서와 프로젝트를 조회한다. 조회 옵션(`option`)은 `project`, `document`, `layer_tree`, `named_views`, `layouts`, `current_working_plan`, `runtime`까지 7개가 있다.

```ts
type ProjectOption = "project" | "document" | "layer_tree" | "named_views" | "layouts" | "current_working_plan" | "runtime";
type ViewRef = { name: string; id?: string };

declare const tools: {
  mcp__rhino__context_04_get_project_info(args: {
    connection_id: string;
    // 세션 시작 시, `document`조회를 강력히 권한다.
    option?: ProjectOption[] | null;
    // Plan ID, 문서 실행 번호와 RhinoCode pipe ID도 조회한다.
    include_ids?: boolean;
    // 등록 파일만 페이지로 읽는다. 기본 50개, 범위 1~500. offset에 읽은 개수를 더해 total까지 조회한다.
    files_limit?: Integer;
    files_offset?: Integer;
  }): Promise<CallToolResult<{
    status: "executed";
    project?: {
      project_root: string;
      file_name: string | null;
      file_path: string | null;
      is_bound_document: boolean;
      // Plan·Scene에서 참조하는 프로젝트 등록 파일.
      files: Array<{
        file_name: string;
        file_id?: string;
        description: string | null;
        required_attachments: string[];
        notes: string | null;
      }>;
      files_page: { total: Integer; offset: Integer };
      // 현재 Rhino에 첨부한 파일. []는 첨부 없음, null은 조회 실패.
      worksession_files: Array<{ file_path: string }> | null;
      // 현재 열린 문서의 필수 worksession 첨부 중 누락된 목록. []는 누락 없음, null은 worksession_files 조회 실패.
      missing_required_attachments: string[] | null;
    };
    document?: {
      units: string | null;
      absolute_tolerance: number | null;
      angle_tolerance_radians: number | null;
      modified: boolean | null;
      layer_count: Integer | null;
      object_count: Integer | null;
      runtime_serial_number?: Integer | null;
    };
    // document를 명시하면 레이어 트리와 이름만 담은 Named View·Layout 목록도 반환한다. 레이어 이름을 키로 쓰고 하위 레이어를 중첩한다. 말단은 {}이며 조회 실패 시 null이다. inspect_02-get_objects tool의 레이어 필터에는 부모부터 이름을 ::로 이은 전체 경로를 쓴다.
    layer_tree?: Record<string, Record<string, unknown>> | null;
    // option을 생략하거나 document 없이 이 목록을 요청하면 ID를 포함한다. 이름과 ID는 capture_04-defined_view tool의 target에 쓸 수 있다.
    named_views?: ViewRef[] | null;
    // Named View와 같은 ID 규칙을 적용한다.
    layouts?: ViewRef[] | null;
    // 현재 작업 중인 Plan·버전과 산출물 저장 경로를 함께 반환한다. Plan ID는 include_ids=true일 때 제공한다.
    current_working_plan?: {
      database: string;
      // 선택된 Plan이 없으면 null이다.
      plan: {
        name: string;
        id?: string;
        grounding: string;
        goal: string;
        takeaways: string;
        design_rationale: string;
        feedback: string;
      } | null;
      version_no?: Integer;
      read_only?: boolean;
      produced_location: {
        plan_artifact_dir: string | null;  // Plan 전체 폴더
        artifact_dir: string | null;       // 선택된 버전의 산출물 폴더
      };
    };
    runtime?: {
      slot: string;
      scratch_root: string;
      python_executable: string;
      rhinocode: {
        available: boolean;
        languages: string[];
        executable?: string;
        version?: unknown;
        pipe_id?: string;
        message?: string;
      };
    };
    // 조회 실패나 뷰 목록 잘림을 알린다. Named View와 Layout은 각각 최대 128개다.
    warnings?: string[];
    next_step_guide?: string;
  } | { status: "error"; message: string; error_code?: string; warnings?: string[] }>>;
};
```

**입력 제약**

```json
{
  "/files_limit": {"minimum": 1, "maximum": 500},
  "/files_offset": {"minimum": 0}
}
```

### context_05-upsert_project_file

프로젝트에 파일명과 설명, 필수 worksession 첨부 파일 목록, 메모를 등록하거나 갱신한다. 기존 파일은 등록된 대소문자와 실제 저장된 필드를 돌려준다.

```ts
declare const tools: {
  mcp__rhino__context_05_upsert_project_file(args: {
    connection_id: string;
    file_name: string;  // 폴더를 제외한 파일명
    // 생략하거나 null이면 기존 설명을 유지하고, 빈 문자열이면 지운다.
    description?: string | null;
    // 생략하거나 null이면 기존 목록을 유지하고, 빈 배열이면 지운다.
    required_attachments?: string[] | null;
    // 생략하거나 null이면 기존 메모를 유지하고, 빈 문자열이면 지운다.
    notes?: string | null;
  }): Promise<CallToolResult<
    | {
        status: "executed";
        file_name: string;
        file_id?: string;
        description: string | null;
        required_attachments: string[];
        notes: string | null;
      }
    | { status: "error"; message: string }
  >>;
};
```

### context_06-attach_references

현재 Rhino worksession에 참조 `.3dm` 파일을 첨부한다. `context_04-get_project_info` tool에서 `missing_required_attachments`가 보고되면 `attach_missing_required=true`(기본값)로 호출해 필수 참조 파일을 먼저 연결한다.

```ts
declare const tools: {
  mcp__rhino__context_06_attach_references(args: {
    connection_id: string;
    // 추가 첨부할 `.3dm` 파일 경로 배열(프로젝트 루트 기준 상대경로 또는 절대경로). 생략·null이면 필수 첨부만 처리.
    file_paths?: string[] | null;
    // `true`면 현재 활성 문서의 `required_attachments` 중 누락된 파일을 자동으로 함께 첨부. · 기본값 true
    attach_missing_required?: boolean;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<
    | {
        status: "executed";
        requested_paths: string[];
        attached: string[];
        already_attached: string[];
        missing_on_disk: string[];
        failed: Array<{ file_path?: string; path?: string; message?: string }>;
        worksession_files: Array<{ file_path: string }> | null;
        missing_required_attachments: string[] | null;
      }
    | { status: "error"; error_code?: string; message: string; next_step_guide?: string }
  >>;
};
```

## plan

### plan_02-create

Phase 또는 Plan을 만든다. Plan은 버전 1(`version_no=1`, `revision=1`, `status="pending"`)에서 시작한다. `target`과 해당 대상에 허용된 필드를 최상위 인자로 전달한다.

```ts
type PlanningStatus = "pending" | "running" | "paused" | "completed" | "failed" | "blocked";

declare const tools: {
  mcp__rhino__plan_02_create(args: ConditionalInput<{
    connection_id: string;
  } & (
    | {
        target: "phase";
        // 공백만 있는 이름은 거부.
        name: string;
        // 같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음.
        depends_on?: string[] | null;
        description?: string;
        // Phase ID 형식만 검사. 참조 대상의 존재는 확인하지 않음.
        previous_id?: string | null;
        // 기본값 "pending"
        status?: PlanningStatus;
      }
    | {
        target: "plan";
        // 생략하면 goal 또는 grounding 첫 줄에서 생성. 버전 번호(`v01`/`v02`)는 시스템이 자동 넘버링하므로 제목에 직접 적지 않는다. 공백만 있는 제목은 거부.
        title?: string | null;
        // 현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실).
        grounding?: string;
        // 이 Plan에서 합의된 설계 방향·범위·고정 조건·열어둔 탐색 기준. 회차 질문·피드백은 별도로 둔다.
        goal?: string;
        // 하위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음.
        child_plan?: string[] | null;
        // 결과나 결정에 의존하는 관련 Plan. 같은 종류의 ID 형식만 검사. 대상 존재·순환·작업 순서는 확인하거나 강제하지 않음.
        depends_on?: string[] | null;
        // context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열. 입력 순서를 유지하며 생략하면 연결 없이 시작.
        file_name?: string[];
        holon_ids?: string[] | null;
        // 상위 Plan의 존재를 검사하거나 상대 Plan을 자동 수정하지 않음.
        parent_plan?: string[] | null;
        phase_id?: string;
        // 작업 순서상 직전 Plan. Plan ID 형식만 검사. 참조 대상의 존재는 확인하지 않음.
        previous_id?: string | null;
        scene_ids?: string[] | null;
      }
  )>): Promise<CallToolResult<{
    error_code?: string;
    message?: string;
    phase?: {
      phase_id?: string;
    };
    plan?: {
      plan_id?: string;
      version_no?: Integer;
    };
    status?: string;
  }>>;
};
```

### plan_03-set_working

현재 연결에서 작업할 Plan과 버전을 선택하고 계층형 `<plan_dir>/<NN>`(`01`, `02`, ...) 산출물 폴더를 자동 넘버링해 생성·바인딩한다(버전 번호는 시스템이 자동 부여하며 직접 입력하지 않는다).
- `mode="start"`(기본값 · 작업 착수): 현재 버전을 바인딩하고 상태를 `running`으로 전환하며 필요 시 `grounding`·`feedback` 등을 갱신한다.
- `mode="next_version"`(다음 차수 · wrap-up 후 자동 넘버링): 현재 버전(`Version N`)에 `takeaways`·`design_rationale`·`output_refs`·`feedback`을 마감 기록한 뒤, 다음 버전(`Version N+1`, 폴더 `Version_NN`)을 자동 생성하고 `grounding`·`goal`을 이어받으며 새 버전의 `feedback`은 비워 둔다.
- `mode="complete"`(작업 완료): 2단계 정리 게이트로 동작한다. 미정리 Layout·Named View가 있거나 `completed_summary`가 비어 있으면 먼저 `status="cleanup_pending"`과 `cleanup_audit`을 반환하며, 정리·저장 후 `cleanup_confirmed=true`·`cleanup_note`와 함께 다시 호출하면 `status="completed"`로 완료한다.
`cleanup_temp=true`이면 선택 저장 후 Rhino의 `temp` 하위 레이어·객체를 정리한다.

```ts
declare const tools: {
  mcp__rhino__plan_03_set_working(args: {
    connection_id: string;
    // plan_02-create tool 또는 plan_08-list tool에서 얻은 ID.
    plan_id: string;
    // `start`(작업 착수/이어하기), `next_version`(현재 차수 wrap-up 후 다음 Version 자동 생성), `complete`(사용자 확인 후 2단계 정리 게이트로 완료). · 기본값 "start"
    mode?: "start" | "next_version" | "complete";
    // 현재 버전에 기록할 사용자 피드백(`next_version`에서는 마감되는 직전 버전에 저장됨).
    feedback?: string;
    // `true`면 Rhino 문서의 Temp 하위 레이어·객체를 함께 정리. · 기본값 false
    cleanup_temp?: boolean;
    // 선택적 폴더명 재정의. 생략하면 `parent_plan` 계층에 따라 `.rhinobeyond/produced/<file_id>/<상위 plan_id>/<plan_id>`를 자동 사용. 버전 번호(`01`/`v01`/`Version_01` 등)는 입력 불가.
    artifact_name?: string;
    // 출발 기준(현황). `next_version`에서는 새로 열리는 다음 버전의 `grounding`으로 기록.
    grounding?: string | null;
    // 이번 버전에서 발전·구축된 설계 변화와 결과(작업 로그 금지). `next_version`에서는 마감되는 현재 버전에 기록.
    takeaways?: string | null;
    // `takeaways`의 설계 발전을 이끈 발상·판단 근거. `next_version`에서는 마감되는 현재 버전에 기록.
    design_rationale?: string | null;
    // 이번 버전의 제출 산출물 참조(PDF·검토 도면 등, `.3dm` 모델 파일 제외). `next_version`에서는 마감되는 현재 버전에 기록.
    output_refs?: string[] | null;
    // Plan 완료 시(`mode="complete"`) 최종 설계 결정·수행 작업·산출물·결론 요약. 버전 반복 중에는 비워 두고, 빈 문자열은 내용 삭제.
    completed_summary?: string | null;
    // `mode="complete"` 1차 점검(`cleanup_pending`)에서 반환된 임시 Layout·Named View·스텀디 객체를 정리·저장한 뒤 `true`로 확정. · 기본값 false
    cleanup_confirmed?: boolean;
    // 완료 시 정리·유지 근거 메모(예: 삭제/보존한 Layout·Named View 목록).
    cleanup_note?: string;
  }): Promise<CallToolResult<{
    artifact_dir?: string | null;
    changed?: boolean;
    cleanup_audit?: {
      layout_count?: Integer;
      layout_names?: string[];
      named_view_count?: Integer;
      named_view_names?: string[];
      local_clipping_plane_count?: Integer;
      layout_references?: Array<{
        layout_name?: string;
        clipping_plane_ids?: string[];
        display_modes?: string[];
      }>;
      local_clipping_planes?: Array<{
        id?: string;
        name?: string;
        used_by_layouts?: string[];
      }>;
      unreferenced_local_clipping_planes?: Array<{
        id?: string;
        name?: string;
      }>;
    };
    cleanup_checklist?: string[];
    cleanup_note?: string;
    cleanup_required?: boolean;
    cleanup_state?: "not_started" | "rolled_back" | "unknown";
    completed_summary?: string;
    error_code?: string;
    feedback?: string;
    goal?: string;
    grounding?: string;
    message?: string;
    missing_completed_summary?: boolean;
    next_step_guide?: string;
    plan_artifact_dir?: string;
    plan_id?: string;
    plan_status?: PlanningStatus;
    previous_version_no?: Integer;
    requires_reconciliation?: boolean;
    status?: string;
    title?: string;
    version_no?: Integer;
    warnings?: string[];
    working?: boolean;
  }>>;
};
```

### plan_05-get

Phase 또는 Plan 작업 기록 조회. `target`과 해당 대상의 필드를 최상위 인자로 전달한다. `include_details=true`로 상세를 포함. 다음 작업에 필요한 파일은 반환된 프로젝트 상대경로로 열어 확인.

과거 `version_no`를 지정하면 읽기 전용(`read_only=true`) 기록을 반환.

```ts
declare const tools: {
  mcp__rhino__plan_05_get(args: ConditionalInput<{
    connection_id: string;
  } & (
    | {
        target: "phase";
        phase_id: string;
        include_details?: boolean;
      }
    | {
        target: "plan";
        plan_id: string;
        include_details?: boolean;
        // 1 이상. 생략·`null`은 최신 버전.
        version_no?: Integer | null;
      }
  )>): Promise<CallToolResult<{
    error_code?: string;
    // Plan의 순서 있는 프로젝트 파일명.
    file_name?: string[];
    phase_id?: string;
    message?: string;
    name?: string;
    phase?: {
      depends_on?: string[];
      description?: string;
      // 이관 전에 Phase에 연결된 파일 후보. Plan의 작업 내용을 확인한 뒤 plan_12-update tool로 필요한 파일을 지정.
      legacy_file_candidates?: string[];
      plan_titles?: string[];
      previous_id?: string | null;
    };
    plan?: {
      // 이 버전의 산출물 폴더(`<plan_dir>/<NN>`, 예: `01`, `02`). 선택 전이면 빈 문자열.
      artifact_dir?: string;
      artifact_refs?: string[];
      child_plan?: string[];
      completed_summary?: string;
      // 한국 시간 `YYYY-MM-DD-HH:MM`.
      created_at?: string;
      depends_on?: string[];
      design_rationale?: string;
      feedback?: string;
      goal?: string;
      grounding?: string;
      holon_ids?: string[];
      input_refs?: string[];
      output_refs?: string[];
      parent_plan?: string[];
      phase?: {
        name?: string;
        phase_id?: string;
      } | null;
      // 버전별 폴더를 담는 Plan 루트(`.rhinobeyond/produced/[<file_id>/]<상위 plan_id>/<plan_id>`).
      plan_artifact_dir?: string;
      previous_id?: string | null;
      scene_ids?: string[];
      takeaways?: string;
      // 한국 시간 `YYYY-MM-DD-HH:MM`.
      updated_at?: string;
    };
    plan_id?: string;
    // 과거 버전이면 `true`. 수정 전 최신 기록 재조회.
    read_only?: boolean;
    status?: PlanningStatus | "error";
    type?: "phase" | "plan";
    version_no?: Integer;
  }>>;
};
```

### plan_08-list

Phase·Plan 목록 또는 한 Plan의 버전 목록 조회. `target`과 해당 대상의 필드를 최상위 인자로 전달한다. `offset` 미지원.

```ts
declare const tools: {
  mcp__rhino__plan_08_list(args: ConditionalInput<{
    connection_id: string;
  } & (
    | {
        target: "phase";
        // `description`은 설명, `audit`는 생성·수정 시각, `all`은 전체. 기존 `scope`는 추가 필드 없이 허용. 생략하거나 비우면 요약 반환.
        field_groups?: string[] | null;
        // 1~500 (version 조회는 버전 번호 오름차순 반환). · 기본값 50
        limit?: Integer;
      }
    | {
        target: "plan";
        // 1~500 (version 조회는 버전 번호 오름차순 반환). · 기본값 50
        limit?: Integer;
        // 생략하거나 비우면 Phase 소속 여부와 관계없이 조회.
        phase_id?: string;
        // 생략하거나 비우면 Scene 연결 여부와 관계없이 조회.
        scene_id?: string;
        // 생략하거나 비우면 상태 필터를 적용하지 않음.
        status?: "" | PlanningStatus;
      }
    | {
        target: "version";
        plan_id: string;
        // 1~500 (version 조회는 버전 번호 오름차순 반환). · 기본값 50
        limit?: Integer;
      }
  )>): Promise<CallToolResult<{
    error_code?: string;
    limit?: Integer;
    message?: string;
    phases?: Array<{
      depends_on?: string[];
      // `description` 또는 `all` 그룹에서 반환.
      description?: string;
      name?: string;
      phase_id?: string;
      plan_count?: Integer;
      previous_id?: string | null;
      status?: string;
      // `audit` 또는 `all` 그룹에서 반환.
      created_at?: string;
      updated_at?: string;
    }>;
    plan_id?: string;
    plans?: Array<{
      completed_summary?: string;
      // Plan의 순서 있는 프로젝트 파일명.
      file_name?: string[];
      plan_id?: string;
      status?: string;
      title?: string;
      version_no?: Integer;
    }>;
    status?: string;
    total?: Integer;
    truncated?: boolean;
    version_no?: Integer;
    versions?: Array<{
      artifact_dir?: string;
      created_at?: string;
      feedback?: string;
      status?: string;
      updated_at?: string;
      version_no?: Integer;
    }>;
  }>>;
};
```

**입력 제약**

```json
{
  "/limit": {"minimum": 1, "maximum": 500}
}
```

### plan_09-rename_artifact_folder

버전 1에서 산출물 폴더를 소유한 Plan의 루트 폴더명을 바꾼다. 새 버전을 만든 뒤에는 이전 버전 경로 보존을 위해 이름을 바꿀 수 없다. 새 Plan은 첫 plan_03-set_working tool에서 `artifact_name`으로 이름을 정한다.

```ts
declare const tools: {
  mcp__rhino__plan_09_rename_artifact_folder(args: {
    connection_id: string;
    // 경로 대신 폴더명 하나. `YYMMDD_` 접두사가 없으면 현재 날짜를 붙임. Windows 금지 문자 사용 불가.
    name: string;
    // 생략하거나 비우면 현재 선택된 Plan 사용.
    plan_id?: string;
  }): Promise<CallToolResult<{
    artifact_dir?: string | null;
    error_code?: string;
    message?: string;
    // 폴더 이름이 실제로 변경된 경우에만 반환.
    previous_artifact_dir?: string;
    status?: string;
  }>>;
};
```

### plan_12-update

Phase 또는 Plan의 현재 버전 작업 정보·상태·입출력 참조·판단 기록을 수정한다. `target`과 해당 대상에 허용된 필드를 최상위 인자로 전달한다.

`depends_on`은 `add`/`remove` 패치. `input_refs`, `output_refs`, `artifact_refs` 및 나머지 대상·상하위 관계 배열은 전체 교체. 생략·`null`은 기존 값 유지, 교체 배열의 `[]`는 전체 삭제.

응답 `status`는 모두 반영해 값이 바뀌면 `updated`, 바뀐 값이 없으면 `no_change`, 변경과 건너뛴 항목이 함께 있으면 `partial_success`. 이미 추가된 값, 없어서 지울 수 없는 값, 중복·잘못된 값과 두 목록에 동시에 넣은 값은 issues에서 확인.

Plan 완료(`target="plan"`, `status="completed"`)는 여기서 차단(`use_set_working_complete`)되며 `plan_03-set_working` tool(`mode="complete"`)로만 처리한다.

```ts
type StringListPatch = { add?: string[]; remove?: string[] };

declare const tools: {
  mcp__rhino__plan_12_update(args: ConditionalInput<{
    connection_id: string;
  } & (
    | {
        target: "phase";
        // plan_08-list tool의 `target="phase"` 결과에 있는 `phases[].phase_id` 또는 plan_05-get tool의 phase_id.
        phase_id: string;
        // 같은 종류의 Phase ID만 사용. 대상 존재·순환·완료 여부는 검사하지 않음.
        depends_on?: StringListPatch | null;
        // 빈 문자열은 설명 삭제.
        description?: string | null;
        // 빈 이름은 거부.
        name?: string | null;
        // 빈 문자열은 연결 해제.
        previous_id?: string | null;
        status?: PlanningStatus | null;
      }
    | {
        target: "plan";
        // plan_08-list tool의 target="plan" 응답에 있는 plans[].plan_id 또는 plan_05-get tool의 plan_id
        plan_id: string;
        artifact_refs?: string[] | null;
        // 상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음.
        child_plan?: string[] | null;
        // 결과나 결정에 의존하는 관련 Plan. Plan ID 형식만 검사. 대상 존재·자기 참조·순환은 확인하지 않으며 순서나 완료도 강제하지 않음.
        depends_on?: StringListPatch | null;
        // `takeaways`에 담긴 설계 발전을 이끈 발상·문제의식·트레이드오프 판단 근거. 빈 문자열은 내용 삭제.
        design_rationale?: string | null;
        // Plan 완료 시(또는 완료된 Plan 보완 시) 최종 설계 결정·수행 작업·산출물·결론 요약. 버전 반복 중에는 비워 두고, 빈 문자열은 내용 삭제.
        completed_summary?: string | null;
        // 이번 버전의 `output_refs`에 대한 사용자 피드백·스케치·지적. 비어 있으면 진행 중, 채워지면 다음 버전 `grounding`으로 이어지는 연결 고리. 빈 문자열은 내용 삭제.
        feedback?: string | null;
        // context_04-get_project_info tool의 `project.files`에 등록된 파일명 배열로 교체. 입력 순서를 유지. 생략·`null`은 유지, `[]`는 연결 해제.
        file_name?: string[] | null;
        // 이 Plan에서 합의된 설계 방향·범위·고정 조건·완료 기준. 합의한 범위·고정 조건은 사용자 확인 후에만 변경한다.
        goal?: string | null;
        // 현재 대상 공간·장면·도면의 현황과 출발 기준(직전 버전에서 이어받은 상태·검증된 사실). 빈 문자열은 내용 삭제.
        grounding?: string | null;
        holon_ids?: string[] | null;
        // 이번 버전 설계의 출발·참고 입력 참조 배열(전체 교체). 항목마다 `<항목 유형>: <이름·경로 등 참조 내용>`을 적는다. 예: `file: drawings/A-101.pdf`(프로젝트 루트 기준 상대경로), `layout: A-101`(Rhino Layout 이름), `named view: Entrance`(Named View 이름). 생략·`null`은 유지, `[]`는 비운다.
        input_refs?: string[] | null;
        // 이번 Plan 버전에서 만들어 제출한 구체적 설계 산출물 배열(전체 교체). 예: `file: .rhinobeyond/produced/<file_id>/plan_xxx/01/review.pdf`, `layout: 1F_PLAN`, `named view: Entry_Iso`. 작업 중인 `.3dm` 프로젝트 모델 파일은 여기에 넣지 말고 `file_name`에 등록한다. 생략·`null`은 유지, `[]`는 비운다.
        output_refs?: string[] | null;
        // 상대 Plan을 자동 수정하거나 참조 대상의 존재를 검사하지 않음.
        parent_plan?: string[] | null;
        // 빈 문자열은 Phase 소속 해제.
        phase_id?: string | null;
        // 작업 순서상 직전 Plan. 빈 문자열은 연결 해제.
        previous_id?: string | null;
        scene_ids?: string[] | null;
        // `completed`는 이 도구에서 차단됩니다. plan_03-set_working tool(mode='complete')를 사용하세요.
        status?: PlanningStatus | null;
        // 작업 로그(`~했다`)가 아니라, `grounding`에서 출발해 이번 버전에서 발전·구축된 설계안의 공간·구축·동선 변화와 확인된 결과. 빈 문자열은 내용 삭제.
        takeaways?: string | null;
        // 빈 제목은 거부.
        title?: string | null;
      }
  )>): Promise<CallToolResult<{
    // 실제 저장 값이 바뀌었으면 true.
    changed?: boolean;
    error_code?: string;
    // 이 목록에 없는 변경은 저장되었을 수 있음.
    issues?: Array<{
      field?: string;
      // 해당 패치 배열에서의 0 기반 위치.
      index?: Integer;
      // `add` 또는 `remove`.
      operation?: string;
      reason?: string;
      value?: unknown;
    }>;
    message?: string;
    next_step_guide?: string;
    phase?: {
      phase_id?: string;
      status?: PlanningStatus;
    };
    plan?: {
      plan_id?: string;
      status?: PlanningStatus;
      version_no?: Integer;
    };
    // 수정 결과. 실제 변경은 updated, 무변경은 no_change, 변경과 건너뛴 항목이 함께 있으면 partial_success.
    status?: "updated" | "no_change" | "partial_success" | "error";
  }>>;
};
```

## script

### script_01-run_project_python

선택한 작업 Plan의 버전 산출물 폴더(`plan_03-set_working`으로 지정)에서 Python을 실행한다. 상대 경로로 산출물을 쓰고 JSON 결과는 result에 할당한다.

```ts
type LogPage = { returned_bytes?: Integer; retained_bytes?: Integer; next_offset?: Integer | null };
type ExecutionReceipt = {
  request_id?: string; status?: string; completed?: boolean; pending?: boolean;
  mutation_state?: string; completion_state?: string; connection_state?: string;
  timed_out?: boolean; uncertain?: boolean;
  diagnostics_truncated?: boolean;
  result?: unknown; result_error?: string | null; result_display_error?: string | null;
  error_code?: string; message?: string;
  result_file?: string; result_bytes?: Integer; result_sha256?: string;
  stdout_preview?: string; truncated?: boolean;
  result_page?: {
    type?: string; unit?: string; available_fields?: string[]; metadata_truncated?: boolean;
    pages?: Record<string, { returned?: Integer; total?: Integer; next_offset?: Integer | null }>;
  };
};

declare const tools: {
  mcp__rhino__script_01_run_project_python(args: {
    connection_id: string;
    // 동기식 Python. doc과 scriptcontext.doc은 연결 문서. 상대 경로는 산출물 폴더 기준.
    code: string;
    // 1~600초, 기본 60. 60초 이내에 완료를 확인하지 못하면 pending과 request_id를 반환할 수 있다.
    timeout_seconds?: Integer;
  }): Promise<CallToolResult<ExecutionReceipt & { artifact_dir?: string | null }>>;
};
```

**입력 제약**

```json
{
  "/timeout_seconds": {"minimum": 1, "maximum": 600}
}
```

### script_02-run_rhino

RhinoCode에서 직접 Rhino 명령(`language="command"`) 또는 내부 Python 3(`language="python"`, 기본값)·Python 2(`language="python2"`)·C# 문장 본문(`language="csharp"`/`"csharp-script"`)을 실행한다.

반복 작업(단면 스타일·레이어 상태·페이지 주석·클리핑 평면 등)은 직접 코드를 작성하기 전에 `context_01-get_policy` tool(`policy="script_preset"`)로 내장 프리셋을 먼저 확인하고 `script_path="preset:..."` + `preset_params`로 실행한다. 내장 프리셋 목록:
- `preset:clipping/create_clipping_plane.cs`
- `preset:drawing/add_page_annotations.cs`
- `preset:drawing/set_layer_section_style.cs`
- `preset:drawing/set_layer_state.cs`

RhinoCommon·`doc`/`result`/`result_json` 계약은 `context_01-get_policy` tool(`policy="rhinocode"`)을 참고한다. 관리 출력은 `plan_03-set_working`으로 선택한 현재 버전의 산출물 폴더에 기록한다. 실행 완료가 불확실하면 `script_03-get_execution` tool에 `request_id`를 전달해 실행 기록과 모델 상태를 확인한다. 연결이 `recovering`이면 `_Cancel`이나 원래 명령을 보내지 말고 기존 연결과 실행 ID로 결과를 조회한다. `ready` 상태에서 비모달 명령행 입력 대기만 확인된 경우 `language="command"`, `script="_Cancel"`을 한 번만 보낸다. 모달 창이 뜨면 중단하고 보고한다.

직접 명령에서 Worksession 단독 호출과 Current·Active·Open·Pause 옵션은 입력 대기나 문서 교체를 피하기 위해 실행 전에 거부한다. 현재 문서와 참조는 `context_04-get_project_info` tool의 `project` 옵션으로 조회한다.

```ts
declare const tools: {
  mcp__rhino__script_02_run_rhino(args: {
    connection_id: string;
    // Python은 result에 JSON 호환 값, C# 문장 본문은 result_json에 JSON을 할당. doc은 연결 문서. 명령 매크로는 !·Pause·대화상자 없이 종료해야 한다. script와 script_path 중 하나만 비어 있지 않게 전달.
    script?: string;
    // 프로젝트, 내장 프리셋(`preset:<분류>/<파일>`), 또는 임시 폴더 안의 스크립트 파일 경로(utf-8-sig 읽기, Windows는 cp949·mbcs fallback 지원). script와 동시에 지정할 수 없다.
    script_path?: string;
    // 기본값 "python" (Python 3)
    language?: "python" | "python2" | "csharp" | "csharp-script" | "command";
    // 1~600초, 기본 60. 60초 이내에 완료를 확인하지 못하면 pending과 request_id를 반환할 수 있다.
    timeout_seconds?: Integer;
    // true이거나 stdout이 임계값을 넘으면 전체 출력을 result_file에 저장하고 stdout_preview와 truncated=true를 반환. 기본값 false
    compact_output?: boolean;
    // `script_path`로 지정한 프리셋(`PRESET_PARAMS_JSON` 자리표시자 포함)에 주입할 입력 JSON 객체.
    preset_params?: Record<string, unknown> | null;
  }): Promise<CallToolResult<ExecutionReceipt>>;
};
```

**입력 제약**

```json
{
  "/timeout_seconds": {"minimum": 1, "maximum": 600}
}
```

### script_03-get_execution

실행 상태·결과·로그를 조회한다. 결과의 배열은 항목, 문자열은 문자, 로그는 바이트 단위로 페이지를 읽는다.

```ts
declare const tools: {
  mcp__rhino__script_03_get_execution(args: {
    connection_id: string;
    // 정상 완료에서도 CLI·Undo·호출 식별 근거를 diagnostics에 포함.
    include_diagnostics?: boolean;
    // 기본값 true
    include_ids?: boolean;
    // 기본값 true
    include_result?: boolean;
    // stdout·stderr와 CLI 로그 포함
    include_stdout?: boolean;
    // 결과 페이지당 1~1000. 로그에는 별도 크기 제한 적용 · 기본값 100
    limit?: Integer;
    // 기본값 0
    offset?: Integer;
    // 생략 시 현재 연결의 최근 실행. 시간 초과 후에는 반환된 ID를 지정.
    request_id?: string;
    // 객체 결과의 최상위 키 또는 객체 배열의 각 행에서 유지할 키
    result_fields?: string[] | null;
  }): Promise<CallToolResult<ExecutionReceipt & {
    stdout?: string; stderr?: string; cli_stdout?: string; cli_stderr?: string;
    stdout_page?: LogPage; stderr_page?: LogPage; cli_stdout_page?: LogPage; cli_stderr_page?: LogPage;
    native_completed?: boolean; cleanup_errors?: unknown[]; requires_reconnect?: boolean; recovery_only?: boolean;
    // include_result=false일 때 보관된 결과 유무.
    result_available?: boolean;
    // 상세 요청 또는 실패·미확정 실행의 근거. 요청한 로그가 잘리거나 읽히지 않은 경우와 연결 종료 후 조회한 실행의 Rhino 식별 정보도 포함한다.
    diagnostics?: Record<string, unknown>;
  }>>;
};
```

**입력 제약**

```json
{
  "/limit": {"minimum": 1, "maximum": 1000},
  "/offset": {"minimum": 0}
}
```

### script_04-save_document

연결 문서 전체를 기존 .3dm 경로에 저장한다. 작업 결과 제출·보고 전이나 사용자가 영구 저장을 요청할 때 사용한다.

```ts
declare const tools: {
  mcp__rhino__script_04_save_document(args: {
    connection_id: string;
  }): Promise<CallToolResult<{
    error_code?: string;
    message?: string;
    modified?: boolean;
    requires_reconciliation?: boolean;
    // 저장이 미확정이면 null이다. 재호출 전 문서 상태를 확인한다.
    saved?: boolean | null;
    status?: string;
  }>>;
};
```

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
  }): Promise<CallToolResult<{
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
type TermFilter = Terms | string | string[];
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
    // layer·name·object_type·block·material은 {include, exclude} 외에 단일 문자열 또는 문자열 배열 축약(include로 정규화)도 허용한다. layer는 전체 경로 또는 GUID, object_type은 Rhino ObjectType 이름과 별칭(ClippingPlane·Block·Text)을 지원한다. group과 메타데이터의 키 존재 조건은 include·exclude 각각 1..64개다.
    // 한쪽에 2개 이상이면 해당 mode any(하나 이상) 또는 all(모두)이 필수이며 1개일 때도 지정할 수 있다. exclude는 조건을 충족한 객체를 뺀다.
    // 기존 메타데이터 값 배열은 최대 16개 조건을 모두 검사한다. include·exclude의 값 비교는 각각 조건 하나를 받는다.
    filters?: {
      layer?: TermFilter; block?: TermFilter; material?: TermFilter; name?: TermFilter; object_type?: TermFilter;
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
  }): Promise<CallToolResult<{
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
  "/filters/anyOf/0/properties/layer/anyOf/0": {"minProperties": 1},
  "/filters/anyOf/0/properties/layer/anyOf/0/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/layer/anyOf/0/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/layer/anyOf/0/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/layer/anyOf/0/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/layer/anyOf/1": {"minLength": 1},
  "/filters/anyOf/0/properties/layer/anyOf/2": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/layer/anyOf/2/items": {"minLength": 1},
  "/filters/anyOf/0/properties/block/anyOf/0": {"minProperties": 1},
  "/filters/anyOf/0/properties/block/anyOf/0/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/block/anyOf/0/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/block/anyOf/0/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/block/anyOf/0/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/block/anyOf/1": {"minLength": 1},
  "/filters/anyOf/0/properties/block/anyOf/2": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/block/anyOf/2/items": {"minLength": 1},
  "/filters/anyOf/0/properties/material/anyOf/0": {"minProperties": 1},
  "/filters/anyOf/0/properties/material/anyOf/0/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/material/anyOf/0/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/material/anyOf/0/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/material/anyOf/0/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/material/anyOf/1": {"minLength": 1},
  "/filters/anyOf/0/properties/material/anyOf/2": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/material/anyOf/2/items": {"minLength": 1},
  "/filters/anyOf/0/properties/name/anyOf/0": {"minProperties": 1},
  "/filters/anyOf/0/properties/name/anyOf/0/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/name/anyOf/0/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/name/anyOf/0/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/name/anyOf/0/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/name/anyOf/1": {"minLength": 1},
  "/filters/anyOf/0/properties/name/anyOf/2": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/name/anyOf/2/items": {"minLength": 1},
  "/filters/anyOf/0/properties/object_type/anyOf/0": {"minProperties": 1},
  "/filters/anyOf/0/properties/object_type/anyOf/0/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/object_type/anyOf/0/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/object_type/anyOf/0/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/object_type/anyOf/0/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/object_type/anyOf/1": {"minLength": 1},
  "/filters/anyOf/0/properties/object_type/anyOf/2": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/object_type/anyOf/2/items": {"minLength": 1},
  "/filters/anyOf/0/properties/name_contains": {"maxLength": 256},
  "/filters/anyOf/0/properties/group": {"minProperties": 1, "allOf": [{"if": {"properties": {"include": {"minItems": 2}}, "required": ["include"]}, "then": {"required": ["include_mode"]}}, {"if": {"properties": {"exclude": {"minItems": 2}}, "required": ["exclude"]}, "then": {"required": ["exclude_mode"]}}]},
  "/filters/anyOf/0/properties/group/properties/include": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/group/properties/include/items": {"minLength": 1},
  "/filters/anyOf/0/properties/group/properties/exclude": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/group/properties/exclude/items": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/0": {"maxItems": 16},
  "/filters/anyOf/0/properties/user_text/anyOf/0/items/anyOf/0/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/0/items/anyOf/0/properties/any_of": {"minItems": 1, "maxItems": 64},
  "/filters/anyOf/0/properties/user_text/anyOf/0/items/anyOf/1/properties/key": {"minLength": 1},
  "/filters/anyOf/0/properties/user_text/anyOf/1": {"minProperties": 1, "allOf": [{"if": {"properties": {"include": {"minItems": 2}}, "required": ["include"]}, "then": {"required": ["include_mode"]}}, {"if": {"properties": {"exclude": {"minItems": 2}}, "required": ["exclude"]}, "then": {"required": ["exclude_mode"]}}]},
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
  "/filters/anyOf/0/properties/user_dictionary/anyOf/1": {"minProperties": 1, "allOf": [{"if": {"properties": {"include": {"minItems": 2}}, "required": ["include"]}, "then": {"required": ["include_mode"]}}, {"if": {"properties": {"exclude": {"minItems": 2}}, "required": ["exclude"]}, "then": {"required": ["exclude_mode"]}}]},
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
type LayoutDetail = {
  detail_id: string;
  scale: number | null;
  projection: string;
  display_mode: string | null;
  locked: boolean;
  // `layout_details` 섹션에서 전체 클리핑 평면 GUID 배열 반환.
  clipping_plane_ids?: string[];
  // `layouts` 요약 섹션에서는 반복 UUID 배열 대신 활성 클리핑 평면 개수만 반환.
  clipping_plane_count?: Integer;
  bounds_mm: [number, number, number, number] | null;
  camera_target: [number, number, number] | null;
  camera_direction: [number, number, number] | null;
};
type PageAnnotationCounts = {
  text_count: Integer;
  dimension_count: Integer;
  curve_count: Integer;
};
type LayoutEntry = {
  id?: string;
  name?: string;
  details?: LayoutDetail[];
  page_annotation_counts?: PageAnnotationCounts;
};

declare const tools: {
  mcp__rhino__inspect_03_get_document_context(args: {
    connection_id: string;
    // editor 요청 시 공급자·명령·Undo 근거 포함
    include_editor_details?: boolean;
    // 뷰포트 등 선택적으로 ID를 반환하는 항목에 적용
    include_ids?: boolean;
    // 기본값: document, named_views, layouts, layer_tree, display_modes. []이면 조회 항목 없음.
    sections?: Array<"document" | "viewport" | "editor" | "viewports" | "named_views" | "layouts" | "layout_details" | "layer_tree" | "display_modes" | "clipping_planes"> | null;
  }): Promise<CallToolResult<{
    clipping_planes?: Array<{
      id?: string;
      name?: string;
      layer_path?: string;
      clipped_viewport_ids?: string[];
    }> | null;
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
    display_modes?: Array<{
      // 내장 모드의 기본값 기준 용도와 읽을 수 있는 현재 표시 설정. 사용자 정의 모드는 관측된 설정만 안내.
      description: string;
      id?: string;
      name?: string;
    }> | null;
    error_code?: string;
    layer_tree?: string | null;
    layout_details?: LayoutEntry[] | null;
    layouts?: LayoutEntry[] | null;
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

## model

### model_01-assign_material

재료만 바꿀 때는 `floor`와 `structural_role`을 생략(기본값 `floor: []`, `structural_role: "preserve_existing"`)해 객체마다 기존 층과 역할을 유지한다. 여러 재료를 나눠 처리할 때는 각 호출의 성공을 확인한 뒤 다음 묶음을 요청한다. 재료 ID를 기록하고 재료는 ByLayer, 지정 객체의 표시색은 ByMaterial로 설정한다. 직접 지정한 표시색도 교체한다. 블록 인스턴스의 실제 표시는 정의 멤버의 속성에 따라 달라진다. 출력색 설정은 유지되며 ByDisplay 출력은 새 표시색을 따른다. applied_guids는 처리 성공, changed_guids는 실제 변경 대상이다.

```ts
declare const tools: {
  mcp__rhino__model_01_assign_material(args: {
    connection_id: string;
    // 현재 Rhino 객체 GUID
    guids: string[];
    // model_04-list_materials tool의 materials[].material_id
    material_id: string;
    // 객체 속성 UserDictionary의 Floor. 문자열 또는 층 이름 배열을 기록. ""와 []는 기존 값을 보존하고 키가 없으면 빈 문자열을 기록. 생략 시 [].
    floor?: string | string[];
    // "preserve_existing"은 객체별 기존 역할을 보존하고 키가 없을 때만 빈값을 기록한다. 다른 값은 모든 대상의 부재 역할(User Text)을 해당 값으로 변경한다. · 기본값 "preserve_existing"
    structural_role?: StructuralRole | "preserve_existing";
    // research_01-get_construction_guidance tool에 field_groups: ["rules"]를 요청하고 선택한 구법 행의 systems[].construction_detail(라이브러리 등록명)을 그대로 전달. 생략 시 기존 값을 유지하고 없는 키는 만들지 않음. ""는 빈값을 기록.
    construction_detail?: string;
    // research_01-get_construction_guidance tool에서 선택한 같은 행의 systems[].system_id(라이브러리 ID)를 전달. 기록된 ID로 같은 도구에서 역조회. 생략 시 기존 값을 유지하고 없는 키는 만들지 않음. ""는 빈값을 기록.
    construction_system?: string | null;
    // 구법 라이브러리 분류를 객체 속성 User Text에 기록. 생략 시 기존 상태 보존.
    category?: "floor" | "wall" | "roof" | "foundation";
  }): Promise<CallToolResult<{
    applied_guids?: string[];
    category?: string;
    changed_guids?: string[];
    construction_system?: string;
    error_code?: string;
    layer_action?: "created" | "reused";
    // 실제로 다른 레이어로 옮긴 객체 GUID. 같은 레이어에서 재료·표시색만 바꾼 객체는 제외.
    layer_changed_guids?: string[];
    // 자동 배정한 전체 레이어 경로.
    layer_path?: string;
    // 렌더 재료와 함께 material_id를 기록하고 확인한 대상이 있는지 표시
    material_metadata_attached?: boolean;
    message?: string;
    mutation_state?: string;
    result_error?: string;
    rhino_material_name?: string;
    status?: string;
    warnings?: string[];
  }>>;
};
```

**입력 제약**

```json
{
  "/floor": {"default": []}
}
```

### model_02-update_metadata

렌더 재료나 레이어를 바꾸지 않고 객체의 이름·층(Floor UserDictionary)·구축 메타데이터 User Text를 단일 Rhino Undo 기록으로 갱신하거나 지정 키를 제거한다.

```ts
declare const tools: {
  mcp__rhino__model_02_update_metadata(args: {
    connection_id: string;
    // 대상 Rhino 객체 GUID (1..4096개).
    guids: string[];
    // 객체 속성 Name. 생략 시 유지, ""는 이름 지움.
    name?: string | null;
    // 객체 속성 UserDictionary의 Floor. 생략 시 유지.
    floor?: string | string[] | null;
    // 객체 속성 User Text의 structural_role. 생략 시 유지, ""는 빈값 기록.
    structural_role?: string | null;
    // 객체 속성 User Text의 category. 생략 시 유지, ""는 빈값 기록.
    category?: string | null;
    // research_01-get_construction_guidance tool의 system_id. 생략 시 유지, ""는 빈값 기록.
    construction_system?: string | null;
    // 객체 속성 User Text의 construction_detail. 생략 시 유지, ""는 빈값 기록.
    construction_detail?: string | null;
    // 렌더 재질·레이어를 변경하지 않고 제거할 User Text 또는 UserDictionary(Floor) 키 목록.
    clear_keys?: string[] | null;
    // 생략 시 연결의 저장 문서 경로를 사용. 지정 값은 연결 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    status?: "executed" | "partial" | "error";
    applied_guids?: string[];
    changed_guids?: string[];
    cleared_keys?: string[];
    missing_guids?: string[];
    error_code?: string;
    message?: string;
    next_step_guide?: string;
    mutation_state?: string;
    result_error?: string;
  }>>;
};
```

**입력 제약**

```json
{
  "/guids": {"minItems": 1, "maxItems": 4096}
}
```

### model_03-edit_planar_faces

일반 모델에서 서로 다른 닫힌 Brep의 평면을 한 면씩 단일 Undo 기록으로 이동한다. 한 면도 edits 배열에 넣고, 같은 객체를 다시 편집하기 전에 면과 geometry_crc를 다시 조회한다.

```ts
declare const tools: {
  mcp__rhino__model_03_edit_planar_faces(args: {
    connection_id: string;
    // 서로 다른 Brep 1..32개.
    edits: Array<{
      // 연결 문서에서 관찰한 잠기지 않은 최상위 닫힌 Brep의 GUID.
      object_id: string;
      // geometry_crc와 같은 관찰의 평면 인덱스. 0부터 시작.
      face_index: Integer;
      // 면 인덱스와 같은 관찰의 geometry_crc.
      expected_geometry_crc: Integer;
      // 문서 단위의 유한한 XYZ 값 3개. 면 법선 방향 성분의 절댓값은 문서 허용오차를 넘어야 한다.
      translation: [number, number, number];
    }>;
    // true면 준비 실패 시 교체를 시작하지 않는다. false면 준비 실패 항목을 제외하고 적용한다.
    stop_on_prepare_error: boolean;
    // 생략 시 연결의 저장 문서 경로를 사용한다. 지정 값은 연결 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    status?: "executed" | "error";
    // 적용을 확인한 객체 GUID.
    executed?: string[];
    error?: {
      message: string;
      items: Array<{
        object_id: string;
        // rejected·failed는 미적용, not_attempted는 교체 미시도, unknown은 결과 미확인.
        status: "rejected" | "failed" | "not_attempted" | "unknown";
        reason: string;
      }>;
    };
    error_code?: string;
    message?: string;
    // partial 또는 unknown이면 같은 배치를 자동 재실행하지 않는다.
    mutation_state?: "not_started" | "applied" | "partial" | "unknown";
    requires_reconciliation?: boolean;
  }>>;
};
```

**입력 제약**

```json
{
  "/edits": {"minItems": 1, "maxItems": 32},
  "/edits/items/properties/face_index": {"minimum": 0, "maximum": 2147483647},
  "/edits/items/properties/expected_geometry_crc": {"minimum": 0, "maximum": 4294967295}
}
```

### model_04-list_materials

라이브러리에서 이름·ID·설명·태그나 분류로 재료를 검색한다. material_id는 model_01-assign_material tool에 전달한다.

```ts
declare const tools: {
  mcp__rhino__model_04_list_materials(args: {
    connection_id: string;
    // 분류와 정확히 일치, 대소문자 구분. 생략하면 전체 분류.
    category?: string;
    // display, physical, metadata, source, paths, audit, all. 생략·빈 배열이면 요약.
    field_groups?: string[] | null;
    // 대소문자 구분 없는 부분 일치
    query?: string;
  }): Promise<CallToolResult<{
    error_code?: string;
    materials?: Array<{
      category?: string;
      name?: string;
      material_id: string;
      // display
      base_color?: number[];
      metallic?: number;
      roughness?: number;
      opacity?: number;
      emission?: unknown;
      ior?: number;
      textures?: unknown;
      ue_material_slot?: string;
      // physical
      density?: number;
      density_kg_m3?: number;
      structural_material?: unknown;
      physical?: unknown;
      // metadata, source, paths, audit
      description?: string;
      tags?: string[];
      source?: unknown;
      provenance?: unknown;
      license?: unknown;
      file?: string;
      created_at?: unknown;
      updated_at?: unknown;
    }>;
    library_dir?: string;
    message?: string;
    total?: Integer;
  }>>;
};
```

## intersect

### intersect_01-find

닫힌 솔리드에서 양의 부피가 겹치는 쌍과 형상이 완전히 동일한 쌍을 각각 센다. 완전 중복 판정은 레이어와 메타데이터에 관계없다. assessment=incomplete여도 확인된 건수는 표시하며, intersections.number=0이어도 unassessed_pairs > 0이거나 assessment=incomplete이면 간섭 없음으로 판정하지 않는다.

블록 내부를 검사하려면 RhinoCode에서 블록 인스턴스를 선택하고 BlockEditNew를 실행한다. inspect_02-get_objects tool을 scope=current, include_ids=true로 호출하고, 현재 편집 레벨의 직속 솔리드 작업 GUID만 object_ids에 전달한다. 하위 블록을 펼치지 않는다. 블록 편집기에서 intersect_02-resolve tool은 사용할 수 없다.

```ts
declare const tools: {
  mcp__rhino__intersect_01_find(args: {
    connection_id: string;
    // 서로 다른 최상위 객체 또는 편집 중인 블록의 직속 솔리드 작업 GUID 1..512개
    object_ids: string[];
    // true이면 배치 변환을 적용해 중첩 블록 구성원까지 검사.
    include_block?: boolean;
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
      // field_groups: ["rules"]에 포함되는 라이브러리 등록명. 선택한 행의 값 그대로 model_01-assign_material tool의 construction_detail에 전달.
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
      // 선택한 구법의 라이브러리 ID. 같은 행의 construction_detail과 함께 model_01-assign_material tool의 construction_system에 이 ID를 전달. 유형 조회에도 사용.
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
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
  } & PlacementDestination>): Promise<CallToolResult<(({ status: "executed"; object_guid: string } & PlacementDestination) |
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
  }): Promise<CallToolResult<{
    assets?: DiagramAsset[];
    error_code?: string;
    message?: string;
    next_offset?: Integer | null;
    total?: Integer;
  }>>;
};
```

## analysis

### analysis_01-list_design_codes

구조 해석의 설계기준 프로필 조회. 프로필 ID는 해석·시각화의 design_code에 전달한다.

```ts
declare const tools: {
  mcp__rhino__analysis_01_list_design_codes(args: {
    connection_id: string;
    // 기본은 요약. 수치와 조합식은 `parameters`로 요청.
    field_groups?: ("parameters" | "source" | "audit" | "all")[] | null;
  }): Promise<CallToolResult<{
    default?: string;
    error_code?: string;
    message?: string;
    // 로딩 중 거절된 사용자 프로필의 문제.
    problems?: string[];
    profiles?: Array<{
      basis?: string;
      // 허용 처짐 L/n의 n.
      deflection_limit_ratio?: number;
      // 구조 해석·시각화의 `design_code`에 전달.
      id: string;
      // 용도별 권장 활하중.
      imposed_floor_kn_m2?: Record<string, number>;
      name?: string;
      uls_expression?: string;
      uls_default?: string;
      // 확인되지 않은 프로필 항목. 빈 배열이면 모든 항목을 확인했다.
      unverified: string[];
    }>;
    user_dir?: string;
  }>>;
};
```

### analysis_02-validate_structure

Rhino 구조 형상을 해석하고 설계기준을 검토한다. Native 해석은 요청한 GUID 중 누락되거나 처리할 수 없는 객체가 있으면 계산 전에 GUID와 사유를 반환한다. 완료 결과는 처짐·내력 등의 항목별 판정과 근거를 구분한다. 실제 엔진과 적용 입력은 실행 이력에 기록한다.

`message` 첫 줄에서 요청한 엔진, 실제 계산 방법, 판정을 구분한다. `status`가 `error` 또는 `unavailable`이면 미산출·미판정으로 표시하고 초기 `results.analysis_method`는 반환하지 않는다. Native가 불안정을 판정한 경우에는 처짐 수치가 없어도 실제 방법(`native`)과 실패 판정을 유지한다.

```ts
type StructuralOptions = {
  // native에서 배치 자산의 자중·내용물·재실자 하중 추가. 다른 하중과 중복을 피한다.
  asset_loads?: boolean;
  // 기본 rigid. simple은 보 강축·가새 양축의 단부 휨을 해제하고 동축 부재·기둥의 연속성을 유지.
  // 곡선 User Text의 release(pinned, pinned_start, pinned_end, rigid)가 우선.
  connections?: AnalysisConnections;
  // 기본 en1990은 선택 프로필의 SLS·ULS 조합 적용. unfactored는 양쪽에 G + Q 사용.
  design_basis?: AnalysisDesignBasis;
  // analysis_01-list_design_codes tool의 프로필 ID. 기본 eurocode, off는 비계수 G + Q.
  design_code?: string;
  // 기본 auto는 native 프레임 해석 우선. 셸 검증 또는 셸 형상으로만 native 입력이 거절된 경우 Karamba 경로를 사용한다.
  // karamba는 api → template → rule_based 순. 실제 경로는 analysis_method와 warnings에서 확인.
  engine?: AnalysisEngine;
  // 강재 중공 단면 제작 방식. 기본 cold_formed는 좌굴 곡선 c, hot_finished는 a(S460은 a0).
  fabrication?: AnalysisFabrication;
  // true는 완전 고정, false는 회전이 자유로운 핀 지점. · 기본값 true
  fixed_supports?: boolean;
  // 바닥 구성층·마감의 추가 고정하중. 기본값 0.
  floor_dead_kn_m2?: number;
  // native 바닥 구획의 용도별 활하중. 45° 양방향 분담, 장단변비가 2:1을 넘으면 일방향. 기본값 0.
  // 가구·재실자 하중이 중복되지 않게 asset_loads와 load_kn을 조정.
  floor_load_kn_m2?: number;
  // 전체 추가 하중. native는 자유 절점에 하향(-Z) 균등 분배. 기본 10, 바닥·자산 하중으로 충당 시 0.
  load_kn?: number;
  // "Steel", "S235", "S355", "Concrete", "C30/37", "Wood", "Timber", "C24", "Aluminium", "Aluminum", "AlMgSi". · 기본값 "Steel"
  material?: AnalysisMaterial;
  // 기본값 true
  self_weight?: boolean;
  // 여러 절점으로 분할한 부재의 처짐 검토용 전체 경간.
  span_m?: number | null;
  // 기본 auto는 초기 불완전성을 반영하고 alpha_cr < 10에서 2차 해석, ≤ 1이면 불안정.
  // off는 초기 불완전성을 생략하는 1차 해석.
  stability?: AnalysisStability;
  // 6.10 또는 6.10ab(부재별로 더 불리한 6.10a/b). 프로필 고정식이 우선하며 충돌 시 경고.
  uls_combination?: AnalysisUlsCombination | null;
};

// 필수 항목 실패가 우선한다. 통과와 미검토가 함께 있으면 일부 통과다. 적용 제외는 집계에서 뺀다.
type AnalysisReviewStatus = "pass" | "fail" | "partial_pass" | "unreviewed";
type StructureReviewCheck = {
  id: string; status: "pass" | "fail" | "unreviewed" | "not_applicable";
  reason: string; value?: number; limit?: number; unit?: string;
};
type StructureCounts = {
  // 요청 객체, 해석 부재, 지점, 분할된 solver 요소를 따로 집계한다.
  input_objects?: Integer; members?: Integer; supports?: Integer; solver_elements?: Integer;
};
type InvalidStructureObject = { guid: string; reason: string; message: string };

declare const tools: {
  mcp__rhino__analysis_02_validate_structure(args: StructuralOptions & {
    connection_id: string;
    // 현재 Rhino 문서의 해석 대상 객체 GUID.
    guids: string[];
    // 네이티브 결과에 부재별 단면력·사용률·처짐과 지점 반력 포함.
    detail?: boolean;
    // beam(기본), truss, shell, frame, canopy, gridshell, membrane, highrise.
    structure_type?: AnalysisStructureType;
  }): Promise<CallToolResult<{
    assumptions?: string[];
    checks?: StructureReviewCheck[];
    confidence?: string;
    counts?: StructureCounts;
    design_code?: {
      id?: string;
      unverified?: string[];
    };
    error_code?: string;
    execution_status?: "completed" | "failed";
    invalid_objects?: InvalidStructureObject[];
    message?: string;
    // native에서 `detail: true`일 때 부재별 상세 검토.
    members?: Array<{
      id?: string; source_guids?: string[]; layer?: string | null; role?: string;
      start_m?: [number, number, number]; end_m?: [number, number, number]; length_m?: number; elements?: Integer;
      section?: string; material?: string; pinned_ends?: { start?: boolean; end?: boolean };
      status?: string; utilization?: number; governing_combination?: string; governing_check?: string;
      n_tension_kn?: number; n_compression_kn?: number; v_max_kn?: number; m_max_knm?: number; t_max_knm?: number;
      cross_section_utilization?: number | null; buckling_utilization?: number | null;
      max_stress_mpa?: number; slenderness?: number | null; chi?: number | null;
      moduli?: string | null; section_class?: Integer | null; buckling_curves?: string[] | null;
      chi_y?: number | null; chi_z?: number | null; lambda_y?: number | null; lambda_z?: number | null;
      cm_y?: number | null; cm_z?: number | null; kyy?: number | null; kzz?: number | null;
      eq_6_61?: number | null; eq_6_62?: number | null; buckling_length_m?: number | null;
      max_displacement_mm?: number; deflection_mm?: number; deflection_ratio?: Integer | null;
    }>;
    supports?: { node?: Integer; position_m?: number[]; restraint?: string; sls?: Record<string, number>;
                 uls?: Record<string, Record<string, number>> }[];
    // indicative 해석에서는 판정이 없을 수 있음(null). 구조 안전 인증은 별도.
    passed?: boolean | null;
    results?: {
      analysis_method?: string;
      deflection_limit_mm?: number;
      max_deflection_mm?: number;
      per_element_utilization?: Array<{
        // 부재 판정을 지배한 하중 조합.
        combination?: string;
        // analysis_03-visualize_structure tool의 display_guids에 재사용.
        source_guids?: string[];
        utilization?: number;
      }>;
      span_m?: number;
      utilization_ratio?: number;
    };
    // 적용 대상인 내력을 확인할 수 있어야 다른 필수 검사와 함께 완전 통과를 부여한다.
    review_status?: AnalysisReviewStatus;
    // 저장에 성공한 실행의 ID. analysis_04-export_structural_report tool에 전달.
    run_id?: Integer;
    status?: string;
    warnings?: string[];
    // 사용률 상위 최대 5개. 시각화의 `display_guids`에 전달.
    worst_member_guids?: string[];
  }>>;
};
```

### analysis_03-visualize_structure

구조 해석의 임시 뷰포트 오버레이를 표시한다. `guids`로 현재 모델을 해석하거나 `run_id`로 저장된 native 검증 결과를 재현한다. `reanalyze: false`는 현재 오버레이의 표시만 갱신하고 `clear: true`는 제거한다.
`engine: "auto"`에서 셸 때문에 Karamba로 전환해야 하지만 바닥 활하중·고정하중 또는 자산 하중을 적용할 수 없으면 `unsupported_shell_loads` 오류를 반환하고 기존 오버레이를 교체하지 않는다.

```ts
declare const tools: {
  mcp__rhino__analysis_03_visualize_structure(args: StructuralOptions & {
    connection_id: string;
    // 원형 부재의 외경.
    beam_diameter_mm?: number | null;
    // 외경을 지정했을 때 기본 두께는 외경의 1/20.
    beam_wall_mm?: number | null;
    clear?: boolean;
    // "displacement" 또는 "utilization". · 기본값 "displacement"
    color_by?: AnalysisColorBy;
    // L/n의 n. 생략하면 설계기준 한계 사용.
    deflection_limit_ratio?: number | null;
    // 오버레이 대상 부재만 지정. 해석에는 `guids` 전체 사용.
    display_guids?: string[] | null;
    // 현재 모델을 새로 해석할 때 필수. 축선 곡선과 지점 점 GUID. 지점 점이 없으면 최하단 절점을 사용한다.
    guids?: string[] | null;
    // false면 변형 없이 표시. 기본값 true.
    physics?: boolean;
    // false면 이 세션이 표시한 현재 오버레이의 배율·색상 등을 갱신한다. 새 해석과 형상 조회를 생략하며 오버레이가 교체되었으면 오류. 기본값 true.
    reanalyze?: boolean;
    // 표시할 부재 비율 0..1. 단계별 시공 재생에 사용. · 기본값 1.0
    reveal?: number;
    // analysis_02-validate_structure tool의 native 실행 ID. 보관 형상과 결과를 사용한다. 원본 모델 경로를 기록하지 않은 과거 실행은 경고를 표시한다. guids, clear: true, reanalyze: false와 함께 사용할 수 없다.
    run_id?: Integer | null;
    // 변형 표시 배율. null은 경간의 약 6%로 자동 조정한다. 생략하면 새 표시에서는 자동, 갱신에서는 현재 배율을 유지한다.
    scale?: number | null;
    title?: string;
    // deflection은 처짐, buckling은 native 해석의 첫 ULS 조합에 대한 좌굴 모드와 alpha_cr을 표시한다. 저장 실행의 좌굴 표시에는 해당 조합의 기록된 alpha_cr이 필요하다.
    view?: AnalysisView;
  }): Promise<CallToolResult<{
    analysis_method?: string;
    buckling?: { alpha_cr: number; combination?: string };
    checks?: StructureReviewCheck[];
    counts?: StructureCounts;
    deflection_limit_mm?: number;
    elements?: Array<{
      max_displacement_mm?: number;
      // display_guids 또는 객체 관찰에 재사용.
      source_guids?: string[];
      utilization?: number | null;
    }>;
    error_code?: string;
    execution_status?: "completed" | "failed";
    invalid_objects?: InvalidStructureObject[];
    max_displacement_mm?: number;
    max_utilization?: number | null;
    message?: string;
    nodes?: Integer;
    // null이면 참고 해석 결과로 재료 내력 판정은 생략.
    passed?: boolean | null;
    review_status?: AnalysisReviewStatus;
    // 저장된 실행의 오버레이를 표시했을 때 해당 ID.
    run_id?: Integer;
    // 변형을 화면에 그릴 때 적용한 과장 배율.
    scale?: number;
    span_m?: number;
    status?: string;
    warnings?: string[];
  }>>;
};
```

### analysis_04-export_structural_report

구조 검증 이력의 Markdown 보고서를 저장한다. 실제 엔진·입력, 검토 항목과 근거, 확인할 수 있는 개수를 담는다. 이력이 없으면 analysis_02-validate_structure tool을 먼저 호출한다.

```ts
declare const tools: {
  mcp__rhino__analysis_04_export_structural_report(args: {
    connection_id: string;
    // run_id 생략 시 최신순으로 최대 500회. · 기본값 50
    limit?: Integer;
    // 관리형은 선택한 Plan 산출물 폴더 기준 상대 경로. 기본 reports/structural-validation.md.
    // 독립 실행의 기본은 사용자 데이터 아래 reports/structural-validation-<timestamp>.md.
    path?: string;
    // analysis_02-validate_structure tool의 실행 ID. 지정한 실행 1건만 내보내며, 없는 ID는 오류.
    run_id?: Integer | null;
  }): Promise<CallToolResult<{
    error_code?: string;
    latest_method?: string;
    message?: string;
    path?: string;
    runs?: Integer;
    status?: string;
  }>>;
};
```

### analysis_05-check_egress

측정한 층 외곽·문턱·유효 폭·경로 길이로 피난 조건을 예비 검토한다. 실제 다각형을 우선하고 직사각형을 대체 입력으로 받는다. XY 경계와 층 기준 Z에는 각각 1 mm 허용오차를 적용한다. 기존 XY 전용 호출은 층 미확인으로 표시하며 종합 통과를 유보한다. 보행거리와 스프링클러 설치 구역의 막다른 복도는 업무용 기준을 적용하므로 `basis`·`source_note`·`warnings`를 적용 법규와 대조한다.

```ts
declare const tools: {
  mcp__rhino__analysis_05_check_egress(args: {
    connection_id: string;
    // 출구당 한 항목. 문턱 중심의 World XYZ 및 유효 폭을 mm로 환산해서 입력한다. 층 정보가 없는 기존 호출은 XY를 받는다. GUID를 주면 현재 문서에서 객체를 확인하며 좌표는 직접 측정값을 사용한다.
    exits: Array<{ object_id?: string; name?: string; x_mm?: number; y_mm?: number; z_mm?: number; width_mm: number }>;
    // 대상 층 이름·기준 Z는 함께 입력한다. 높이는 World 좌표계의 mm 값이다.
    floor_name?: string | null;
    floor_elevation_mm?: number | null;
    // 직사각형 층 경계 [min_x, min_y, max_x, max_y].
    plate_bounds_mm?: [number, number, number, number] | null;
    // 실제 층 외곽의 순서대로 나열한 World XY [x, y] 정점. mm 단위, 최대 1024개. 닫는 정점은 생략할 수 있으며 단일 단순 다각형을 사용한다.
    plate_polygon_mm?: Array<[number, number]> | null;
    // 측정한 막다른 복도의 최대 길이. 양수가 없으면 확인 여부는 no_dead_end로 표시한다. · 기본값 0.0
    dead_end_m?: number;
    // 실제 재실 면적. 생략 또는 0이면 외곽 면적을 사용하고, 외곽 면적 초과 시 오류를 반환한다.
    net_area_m2?: number;
    // 조사 결과 막다른 복도가 없음을 확인했을 때 true. 양수 dead_end_m과 함께 지정할 수 없다. · 기본값 false
    no_dead_end?: boolean;
    // business, mercantile, assembly_unconcentrated, classroom, residential, storage. · 기본값 "business"
    occupancy?: EgressOccupancy;
    // 전체 구역 설치 기준. · 기본값 true
    sprinklered?: boolean;
    // 출구가 담당하는 층수. 기본 1. 2층 이상은 최소 2개 출구와 계단 폭 기준 적용.
    stories?: Integer;
    // 입력한 보행거리 중 최댓값을 검사하며, 빈 배열은 미검토다. · 기본값 []
    travel_distances_m?: Array<number>;
  }): Promise<CallToolResult<{
    area_m2?: number;
    checks?: Array<{
      basis?: string;
      check?: string;
      passed?: boolean;
      provided?: number;
      reason?: string;
      required?: number;
      status?: "pass" | "fail" | "unreviewed" | "not_applicable";
    }>;
    error_code?: string;
    floor_elevation_mm?: number;
    floor_name?: string;
    footprint_source?: "polygon" | "bounds";
    // 다각형 또는 직사각형 층 외곽 면적.
    gross_area_m2?: number;
    // index는 exits의 0부터 시작하는 위치. 좌표를 확인할 수 있는 경우 mm로 반환한다.
    invalid_exits?: Array<{ index: Integer; object_id?: string; name?: string; x_mm?: number; y_mm?: number;
                            z_mm?: number; reason_code: string; reason: string }>;
    message?: string;
    // 재실 면적을 용도별 1인당 면적으로 나누어 올림.
    occupant_load?: Integer;
    // 필수 항목을 모두 통과한 경우에만 true다. 미검토·일부 통과·실패는 false다.
    passed?: boolean;
    // 필수 항목의 통과·실패·일부 통과·미검토. 정상 입력은 출구 수·폭을 항상 검토한다.
    review_status?: AnalysisReviewStatus;
    source_note?: string;
    status?: "executed" | "error";
    warnings?: string[];
    xy_tolerance_mm?: number;
    z_tolerance_mm?: number;
  }>>;
};
```

## scene

Holon 등록과 Scene 연결은 별개다. Scene 연결이 0개여도 Holon 등록, 식별자, Rhino 그룹과 구성원, 계층 및 저장된 의미 정보는 그대로 보존한다. 연결 해제는 해당 Scene과의 관계만 삭제한다. Holon의 의미는 `meaning`으로 등록하고 수정한다. 여러 Scene에 연결된 Holon을 수정하면 각 Scene 조회에 같은 최신 값이 표시된다.

### scene_01-add_objects

Rhino 객체 또는 일반 그룹을 Scene에 추가한다. Holon과 그 내부 중첩 그룹은 일반 그룹으로 등록하지 않는다. 인덱스는 각 배열에서 0부터 센다.

```ts
type SceneFieldGroup = "scope" | "state" | "geometry" | "audit" | "all";
type SceneDisplaySync = { status: "confirmed" | "not_connected" | "not_applied" | "unconfirmed"; changed_groups?: Integer; changed_objects?: Integer; message?: string };
type HolonFieldGroup = "references" | "geometry" | "scope" | "audit" | "all";
type ScenePageInput = { limit?: Integer; offset?: Integer };
type ScenePage = { total?: Integer; truncated?: boolean };
type SceneRecord = { scene_id: string; name?: string; description?: string; file_name?: string; units?: SceneUnits; revision?: Integer; created_at?: string; updated_at?: string };
type SceneUnits = "mm" | "cm" | "m" | "in" | "ft";
type HolonDetails = {
  // `references` 또는 `all`과 include_ids=true에서 반환.
  parent_holon_id?: string | null;
  child_holon_ids?: string[];
  scene_ids?: string[];
  rhino_group_id?: string;
  // `geometry` 또는 `all`에서 반환하는 유효 구성원의 경계.
  bounds_mm?: [number, number, number, number, number, number] | null;
  // `scope` 또는 `all`에서 반환.
  file_name?: string;
  model_path?: string;
  // `audit` 또는 `all`에서 반환.
  created_at?: string;
  updated_at?: string;
};

declare const tools: {
  mcp__rhino__scene_01_add_objects(args: {
    connection_id: string;
    // 최대 4096개. object_ids 또는 group_ids가 필요하다.
    object_ids?: string[];
    // 현재 문서의 일반 Rhino 그룹 GUID, 최대 64개.
    group_ids?: string[];
    // scene_07-list tool에서 조회한 Scene ID
    scene_id: string;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    // Holon을 통해 이미 포함된 객체도 해당
    already_present_indices?: Integer[];
    already_present_group_indices?: Integer[];
    failed_group_indices?: Integer[];
    display_sync?: SceneDisplaySync;
    error_code?: string;
    failed_indices?: Integer[];
    message?: string;
    status?: string;
  }>>;
};
```

### scene_02-create

설계 영역이나 프로그램, 상황을 나타내는 Scene 생성

```ts
declare const tools: {
  mcp__rhino__scene_02_create(args: {
    connection_id: string;
    // 빈 이름은 Untitled scene으로 저장.
    name: string;
    description?: string;
    // context_04-get_project_info tool의 project.files에 등록된 파일명으로, 폴더 제외
    file_name?: string;
    units?: SceneUnits;  // 기본 mm
  }): Promise<CallToolResult<{
    error_code?: string;
    message?: string;
    scene?: { scene_id: string; revision: Integer };
    status?: string;
  }>>;
};
```

### scene_03-focus_holons

Holon의 유효 구성원을 선택·격리·확대한다. 격리 해제는 view_change.restore_visibility_command를 쓴다. 카메라와 선택은 별도로 복원한다.

```ts
type FocusView = {
  camera_location?: [number, number, number];
  camera_target?: [number, number, number];
  frustum?: [number, number, number, number, number, number];  // left, right, bottom, top, near, far
  observation_error?: string;
  parallel_projection?: boolean;
  viewport_id?: string;
};

declare const tools: {
  mcp__rhino__scene_03_focus_holons(args: {
    connection_id: string;
    // 서로 다른 ID 1~32개. 유효 최상위 객체는 최대 4096개
    holon_ids: string[];
  }): Promise<CallToolResult<{
    error_code?: string;
    // validate, select, isolate, verify_selection, zoom_selected, redraw 중 실패한 단계.
    failed_stage?: string;
    focus_observation?: {
      after_failure?: FocusView;
      before_zoom?: FocusView;
      // 문서 단위의 대상 합집합 경계.
      target_bounds?: { min: [number, number, number]; max: [number, number, number] };
      target_bounds_error?: string;
      target_count?: Integer;
      zoom_bounding_box?: boolean | null;
      zoom_extents_selected?: boolean | null;
    };
    locked_context_remains_visible?: boolean;
    message?: string;
    model_path?: string;
    // null이면 뷰 변경 적용을 확인하지 못한 상태.
    mutation_applied?: boolean | null;
    // true면 현재 Rhino 상태를 확인한 뒤 다음 작업을 결정.
    requires_reconciliation?: boolean;
    selected_ids?: string[];
    status?: string;
    view_change?: {
      display_mode_changed?: boolean | null;
      isolated?: boolean | null;
      // 격리 가시성만 복구. 카메라와 선택은 별도로 확인.
      restore_visibility_command?: string;
      selection_changed?: boolean | null;
      // selected는 기본 선택 확대, bounding_box는 기본 확대 실패 후 대상 경계로 확대한 경우.
      zoom_method?: "selected" | "bounding_box";
      // 선택 확대 또는 대체 경계 확대를 완료하면 true.
      zoom_selected?: boolean | null;
    };
    viewport_id?: string;
  }>>;
};
```

### scene_04-get

저장된 Scene과 Holon·객체 수를 조회한다. `direct_holons`는 이 Scene에 직접 추가한 Holon만 나열한다. 부모 Holon을 통해서만 포함된 자손은 이 목록에 추가하지 않는다. 현재 Rhino 구성원은 scene_06-get_objects tool에서 확인한다.

```ts
type SceneHolonSummary = { holon_id: string; name: string; meaning: string | null };

declare const tools: {
  mcp__rhino__scene_04_get(args: {
    connection_id: string;
    // scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID
    scene_id: string;
    field_groups?: SceneFieldGroup[] | null;
  }): Promise<CallToolResult<{
    error_code?: string;
    message?: string;
    scene?: Omit<SceneRecord, "scene_id" | "created_at"> & {
      direct_holons?: SceneHolonSummary[];
      direct_group_ids?: string[];
      direct_objects?: Integer;
      // 조회에 사용하는 Holon 루트 수. 직접 연결 목록과 개수가 다를 수 있다.
      holons?: Integer;
      // 직접 등록 또는 제외 override가 있으면 저장된 정보만으로 수를 확정하기 어려워 null 반환
      objects?: Integer | null;
    };
    status?: string;
  }>>;
};
```

### scene_05-get_holon

Holon의 등록 정보와 구성원 조회. live=true로 현재 Rhino 상태를 등록 정보와 대조하고 requires_sync로 동기화 필요 여부를 확인. recursive=true는 Rhino 블록 정의 경계는 유지하며 자손 Holon을 확장. include_ids=true일 때도 입력한 holon_id는 요약에서 생략.

```ts
declare const tools: {
  mcp__rhino__scene_05_get_holon(args: {
    connection_id: string;
    // include_ids=true로 조회하거나 이전 등록 결과에서 확인한 Holon ID
    holon_id: string;
    field_groups?: HolonFieldGroup[] | null;
    // 요청한 필드 그룹에 해당하는 ID만 포함
    include_ids?: boolean;
    live?: boolean;
    recursive?: boolean;
  }): Promise<CallToolResult<{
    error_code?: string;
    holon?: HolonDetails & {
      // 등록 정보와 현재 관찰 결과의 구분은 live_verified로 확인
      availability?: string;
      live_verified?: boolean;
      requires_sync?: boolean;
      name?: string;
      meaning?: string | null;
      object_count?: Integer;
      effective_object_count?: Integer | null;
      objects?: SceneMember[];
      effective_objects?: SceneMember[];
    };
    message?: string;
    status?: string;
  }>>;
};
```

### scene_06-get_objects

현재 Rhino 문서에서 Scene의 직접 객체와 Holon 구성원 조회. Scene에서 제외한 구성원은 생략.
페이지 기본값은 limit=50, offset=0이며 limit은 1~200이다. truncated이면 같은 조건에서 반환한 항목 수만큼 offset을 늘린다.

```ts
type SceneMember = { rhino_guid?: string; holon_id?: string; name?: string; object_type?: string; bounds_mm?: [number, number, number, number, number, number] };

declare const tools: {
  mcp__rhino__scene_06_get_objects(args: ScenePageInput & {
    connection_id: string;
    // scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID
    scene_id: string;
    // 지정한 경로가 연결 문서와 일치해야 함
    expected_model_path?: string;
    field_groups?: SceneFieldGroup[] | null;
    include_ids?: boolean;
  }): Promise<CallToolResult<ScenePage & {
    error_code?: string;
    message?: string;
    // 현재 문서에 존재하지 않는 직접 등록 객체 GUID 목록.
    missing_object_ids?: string[];
    model_path?: string;
    objects?: SceneMember[];
    // 현재 문서에서 누락된 직접 등록 멤버십 수.
    stale_membership_count?: Integer;
    status?: string;
  }>>;
};
```

### scene_07-list

공유 프로젝트 DB의 Scene 목록 조회. Scene 상세는 scene_04-get tool, 현재 Rhino 구성원은 scene_06-get_objects tool로 조회.
페이지 기본값은 limit=50, offset=0이며 limit은 1~200이다. truncated이면 같은 조건에서 반환한 항목 수만큼 offset을 늘린다.

```ts
declare const tools: {
  mcp__rhino__scene_07_list(args: ScenePageInput & {
    connection_id: string;
    field_groups?: SceneFieldGroup[] | null;
    // 확장자를 포함한 정확한 프로젝트 파일명. 생략 시 프로젝트 전체 범위에서 조회
    file_name?: string;
    // 대소문자를 구분하지 않는 부분 검색
    name?: string;
  }): Promise<CallToolResult<ScenePage & {
    error_code?: string;
    message?: string;
    scenes?: SceneRecord[];
    status?: string;
  }>>;
};
```

### scene_08-list_holons

모델에서 저장된 Holon 등록 목록 조회. Scene을 지정하면 연결된 Holon을, 생략하면 기본으로 최상위 Holon을 조회. recursive=true는 자손을 포함하며 이 자손은 Scene에 직접 등록되지 않았을 수 있다. 현재 Rhino 구성원은 scene_05-get_holon tool에서 live=true로 조회.

```ts
type HolonRecord = HolonDetails & { holon_id?: string; name?: string; availability?: string; object_count?: Integer; effective_object_count?: Integer | null; requires_sync?: boolean };

declare const tools: {
  mcp__rhino__scene_08_list_holons(args: {
    connection_id: string;
    // 관리형 세션에서 생략하면 연결된 모델 기준
    expected_model_path?: string;
    field_groups?: HolonFieldGroup[] | null;
    include_ids?: boolean;
    recursive?: boolean;
    scene_id?: string;
  }): Promise<CallToolResult<{
    error_code?: string;
    holons?: HolonRecord[];
    message?: string;
    status?: string;
  }>>;
};
```

### scene_09-remove_holon

Holon 등록 해제. Rhino 형상과 그룹은 보존. 변경 여부가 불확실하면 scene_11-sync_holon tool로 확인한다.

```ts
declare const tools: {
  mcp__rhino__scene_09_remove_holon(args: {
    connection_id: string;
    // 이 Holon을 참조하는 부모 Holon과 Plan의 관계를 먼저 해제
    holon_id: string;
  }): Promise<CallToolResult<{
    error_code?: string;
    expected_model_path?: string;
    holon_id?: string;
    message?: string;
    requires_reconciliation?: boolean;
    status?: string;
  }>>;
};
```

### scene_10-remove_objects

객체를 Scene에서 제외하거나 일반 그룹의 직접 등록을 해제한다. Rhino 형상과 그룹, 다른 Scene 관계는 보존한다. 인덱스는 각 배열에서 0부터 센다.

```ts
declare const tools: {
  mcp__rhino__scene_10_remove_objects(args: {
    connection_id: string;
    // 최대 4096개. object_ids 또는 group_ids가 필요하다.
    object_ids?: string[];
    // 직접 등록한 일반 Rhino 그룹 GUID, 최대 64개.
    group_ids?: string[];
    // scene_07-list tool에서 조회한 Scene ID
    scene_id: string;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    already_absent_indices?: Integer[];
    already_absent_group_indices?: Integer[];
    failed_group_indices?: Integer[];
    display_sync?: SceneDisplaySync;
    error_code?: string;
    failed_indices?: Integer[];
    message?: string;
    status?: string;
  }>>;
};
```

### scene_11-sync_holon

현재 Rhino 구성원으로 Holon 등록 정보를 갱신한다. holon_ids 또는 scene_id로 대상을 선택한다. 둘 다 생략하면 연결 모델 전체를 확인한다. holon_ids는 서로 다른 ID 1~64개다. 한 Holon의 그룹 일치를 확인하려면 holon_id와 rhino_group_id를 함께 보낸다. Scene 범위에 부모 Holon이 빠져 있거나 Undo 복원이 해당 문서의 일반 그룹 상한을 넘기면 쓰지 않고 거절한다. 응답의 next_action을 확인한다.

```ts
declare const tools: {
  mcp__rhino__scene_11_sync_holon(args: {
    connection_id: string;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
    // true이면 scene_id 또는 전체 문서 동기화 시 문서에 없는 직접 등록 Scene 객체 멤버십을 정리한다. · 기본값 false
    prune_missing_objects?: boolean;
  } & (
    | { holon_ids: string[]; holon_id?: never; scene_id?: never; rhino_group_id?: never }
    | { holon_id: string; rhino_group_id?: string; holon_ids?: never; scene_id?: never }
    | { scene_id?: string; holon_ids?: never; holon_id?: never; rhino_group_id?: never }
  )): Promise<CallToolResult<{
    // 등록 내용이 바뀐 항목만 계산하며 변경이 없으면 리비전 유지
    changed?: Integer;
    checked?: Integer;
    display_sync?: SceneDisplaySync;
    error_code?: string;
    // 모든 대상의 현재 Rhino 상태를 문제 없이 확인한 경우 true
    live_verified?: boolean;
    message?: string;
    missing_holon_ids?: string[];
    missing_parent_holon_ids?: string[];
    mutation_applied?: boolean | null;
    next_action?: string;
    // 문제 항목과 무관한 유효 등록은 함께 갱신될 수 있음
    problems?: Array<unknown>;
    // prune_missing_objects=true일 때 정리된 직접 등록 객체 GUID 목록
    pruned_object_ids?: string[];
    scene_revisions?: Record<string, Integer>;
    status?: string;
    // present 이외 상태의 등록 수
    unavailable?: Integer;
  }>>;
};
```

### scene_12-update

Scene의 이름, 설명, 프로젝트 파일 연결 수정. 생략하거나 null인 항목은 기존 값을 유지한다. DB 이름 저장과 Rhino 표시 반영은 별도 결과다. Undo/Redo 보존을 위해 현재 Rhino 표시를 쓰지 않으며 타 문서도 열지 않는다.

```ts
declare const tools: {
  mcp__rhino__scene_12_update(args: {
    connection_id: string;
    // scene_07-list tool에서 조회하거나 이전에 기록한 Scene ID
    scene_id: string;
    // 빈 이름은 Untitled scene으로 저장.
    name?: string | null;
    // 빈 문자열은 설명 삭제.
    description?: string | null;
    // 빈 문자열은 파일 연결 해제.
    file_name?: string | null;
  }): Promise<CallToolResult<{
    display_sync?: SceneDisplaySync;
    error_code?: string;
    message?: string;
    scene?: { scene_id?: string; revision: Integer };  // 저장된 값이 바뀌면 증가
    status?: string;
  }>>;
};
```

### scene_13-upsert_holon

건축 요소의 묶음을 Holon으로 등록하거나 갱신한다. 기존 그룹 이름은 Rhino에서 읽는다. 같은 그룹의 일반 Scene 소속은 Holon 연결로 이전한다. 일반 소속이 없는 새 Holon은 Scene 연결 없이 등록한다. 등록 변경 여부가 불확실하면 scene_11-sync_holon tool로 확인한다.

```ts
declare const tools: {
  mcp__rhino__scene_13_upsert_holon(args: {
    connection_id: string;
    // 새 Rhino 그룹을 만들 때 필수. 기존 그룹을 등록할 때는 생략할 수 있으며 Rhino 그룹 이름을 사용한다.
    name?: string;
    // Holon 의미를 설정하거나 수정한다. 생략하면 기존 값을 유지하고 null은 값을 지운다.
    meaning?: string | null;
    // 빈 배열은 기존 자식 분리, 생략은 유지. 자식당 부모 한 개만 허용하며 순환 금지
    child_holon_ids?: string[] | null;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
    // 생략하면 새 Holon 등록
    holon_id?: string;
    // 최상위 Rhino 객체만 지정 가능하며 객체당 Holon 한 개. 생략하면 rhino_group_id 또는 기존 Holon에 연결된 그룹의 구성원을 사용한다. 빈 배열은 child_holon_ids가 있는 부모에만 허용한다.
    object_ids?: string[] | null;
    // 기존 Rhino 그룹을 새 Holon으로 등록하면서 이름을 생략할 때 이 GUID가 필요하다.
    rhino_group_id?: string;
  }): Promise<CallToolResult<{
    display_sync?: SceneDisplaySync;
    error_code?: string;
    expected_model_path?: string;
    holon?: Pick<HolonRecord, "holon_id" | "rhino_group_id" | "availability" | "object_count"> & { live_verified?: boolean };
    holon_id?: string;
    message?: string;
    requires_reconciliation?: boolean;
    status?: string;
  }>>;
};
```

### scene_14-change_holon_membership

연결된 문서의 기존 Holon을 Scene 하나에 연결하거나 해제한다. 마지막 Scene 연결도 해제할 수 있으며 Holon 자체와 저장된 정보는 프로젝트에서 계속 조회할 수 있다. 부모 Holon을 통한 Scene 포함은 유지된다. 성공하면 Scene 상세 조회를 안내한다. 변경 여부가 불확실하거나 등록 정보가 다르고 Holon을 식별할 수 있으면 같은 쓰기를 반복하기 전에 동기화를 안내한다.

```ts
type SceneHolonNextStepGuide =
  | { tool: "scene_04-get"; arguments: { connection_id?: string; scene_id: string }; reason: string }
  | { tool: "scene_11-sync_holon"; arguments: { connection_id?: string; holon_id: string }; reason: string };

declare const tools: {
  mcp__rhino__scene_14_change_holon_membership(args: {
    connection_id: string;
    scene_id: string;
    // scene_04-get tool의 direct_holons 또는 Holon 등록 응답에서 받은 ID.
    holon_id: string;
    operation: "add" | "remove";
    // 생략 시 연결된 문서를 사용한다. 지정 시 그 문서 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    changed?: boolean;
    display_sync?: SceneDisplaySync;
    error_code?: string;
    expected_model_path?: string;
    holon_id?: string;
    message?: string;
    mutation_applied?: boolean | null;
    // beyond에서 기존 연결을 사용할 수 있으면 connection_id를 포함한다.
    next_step_guide?: SceneHolonNextStepGuide;
    operation?: "add" | "remove";
    requires_reconciliation?: boolean;
    // 새 연결의 connection_id를 후속 호출에 사용해야 한다.
    requires_reconnect?: boolean;
    // 실제 변경 시 증가한 해당 Scene의 revision.
    revision?: Integer;
    scene_id?: string;
    status?: string;
  }>>;
};
```

## capture

### capture_02-inspection

작업 화면을 유지하며 여러 시점과 객체 범위를 타일 PNG로 비교한다. 범위는 문서의 표시 상태 기준이며 픽셀 가시성은 이미지에서 확인한다. MCP `ImageContent`를 파일로 오프로드하는 클라이언트(`[Resource offloaded to ...]`)에서는 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 실제 픽셀을 확인한다.

```ts
// inspect_03-get_document_context tool의 display_modes[].id
type DisplayModeId = string;
// path는 프로젝트 상대 경로. temp 파일은 임시 폴더에 저장되고 plan 파일은 Plan captures/에 보관된다.
type CaptureFile = { status?: "saved" | "error"; path?: string; lifetime?: "plan" | "temp"; bytes?: Integer; sha256?: string; error_code?: string; message?: string };
type CaptureUsage = {
  width: Integer; height: Integer; scale_percent: Integer;
  patches_32px: Integer; estimated_image_tokens: Integer; assumption: string;
};

declare const tools: {
  mcp__rhino__capture_02_inspection(args: {
    connection_id: string;
    // 타일 1..16개. preset="iso_4"를 지정하지 않은 경우 필수. 타일별 범위가 비어 있으면 공통 범위 또는 문서 표시 상태를 사용.
    views?: Array<{
      // 기본 current
      direction?: "current" | "top" | "bottom" | "front" | "back" | "left" | "right"
        | "iso_ne" | "iso_nw" | "iso_se" | "iso_sw" | "below_ne" | "below_nw" | "below_se" | "below_sw";
      display_mode?: DisplayModeId;
      // current에서 범위 객체에 맞게 확대. object_ids 필요.
      frame_objects?: boolean;
      label?: string; // 120자 이하
      object_ids?: string[]; // 최상위 객체 GUID 0..512개. 블록 인스턴스 포함.
    }>;
    // 1..뷰 개수. 생략 시 자동 격자(iso_4에서는 기본 2).
    columns?: Integer | null;
    // 모든 타일의 기본 표시 모드(타일별 display_mode 미지정 시 적용).
    display_mode?: DisplayModeId;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
    // 모든 타일에 적용할 Rhino 그룹 GUID 1..64개(object_ids/scene_id/holon_ids와 동시 지정 불가).
    group_ids?: string[] | null;
    // 타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 480
    height?: Integer;
    // 모든 타일에 적용할 Holon ID 1..64개(object_ids/scene_id/group_ids와 동시 지정 불가).
    holon_ids?: string[] | null;
    // 활성화 없이 사용할 모델 뷰포트 GUID. Layout·Detail에서도 지정 가능.
    model_view_id?: string;
    // 모든 타일의 최상위 객체 GUID 1..4096개. 블록 인스턴스 포함. 타일별 object_ids와 동시 지정 불가.
    object_ids?: string[] | null;
    // "iso_4" 지정 시 views 생략 가능하며 iso_ne/iso_nw/iso_se/iso_sw 4개 타일(2열)로 자동 확장.
    preset?: "iso_4" | null;
    // 모든 타일에 적용할 Scene ID(object_ids/holon_ids/group_ids와 동시 지정 불가).
    scene_id?: string;
    // 타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 640
    width?: Integer;
  }): Promise<CallToolResult<{
    // `layout_not_supported` 오류 시 즉시 `model_view_id`로 지정할 수 있는 모델 뷰포트 목록.
    available_model_views?: Array<{
      id: string;
      name: string;
    }>;
    complete?: boolean;
    error_code?: string;
    // 저장에 실패해도 PNG는 전달될 수 있다.
    image_file?: CaptureFile;
    message?: string;
    status?: string;
    // 실패한 타일도 포함.
    tiles?: Array<{
      // 성공한 타일에 실제로 적용된 모드.
      display_mode?: {
        id?: string;
        name?: string;
      };
      // 0부터 시작.
      index?: Integer;
      status?: "executed" | "error";
      error_code?: string;
      message?: string;
      scope?: {
        complete?: boolean;
        eligible_count?: Integer;
        excluded_requested_ids?: string[];
      };
    }>;
  }>>;
};
```

**입력 제약**

```json
{
  "/views": {"minItems": 1, "maxItems": 16},
  "/views/items/properties/display_mode": {"maxLength": 512},
  "/views/items/properties/label": {"maxLength": 120},
  "/views/items/properties/object_ids": {"maxItems": 512, "uniqueItems": true},
  "/columns": {"minimum": 1, "maximum": 16},
  "/display_mode": {"maxLength": 512},
  "/group_ids": {"minItems": 1, "maxItems": 64, "uniqueItems": true},
  "/height": {"minimum": 128, "maximum": 2048},
  "/holon_ids": {"minItems": 1, "maxItems": 64, "uniqueItems": true},
  "/object_ids": {"minItems": 1, "maxItems": 4096, "uniqueItems": true},
  "/width": {"minimum": 128, "maximum": 2048}
}
```

### capture_03-current_view

현재 모델 뷰를 실제 뷰포트 종횡비 그대로 PNG로 캡처한다(왜곡 방지를 위해 임의 픽셀 크기 지정 대신 `scale_percent`로만 균일 배율 조정). `labels=true`를 켜면 화면 위 실제 가시 형상 표면에 번호 배지(#1..)와 GUID 매핑(`labels_legend`)을 함께 제공하는 GUID 태그 시각(vision) 캡처로 동작한다(활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림 반영, 전역 분산 배치). 대상을 지정하면 실제 선택과 카메라가 바뀌며 isolate와 display_mode도 작업 화면에 적용된다.

현재 화면만 캡처하며 객체의 저장 공간을 확인하지 않는다. 응답의 status="executed"는 캡처 실행 성공만 뜻하므로 실제 이미지에서 가림·과도한 축소 여부를 확인한다. `include_image=false`이거나 클라이언트가 MCP `ImageContent`를 오프로드(`[Resource offloaded to ...]`)하는 경우 반환된 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 실제 픽셀을 확인한다. 활성 Detail을 포함한 Layout 탭은 지원하지 않는다.

```ts
type FocusCamera = {
  // 좌표와 프러스텀 경계는 문서 단위.
  camera_location?: [number, number, number];
  camera_target?: [number, number, number];
  // left, right, bottom, top, near, far
  frustum?: [number, number, number, number, number, number];
  observation_error?: string;
  parallel_projection?: boolean;
  viewport_id?: string;
};

type LabelLegendEntry = {
  // 이미지 위 번호 배지(예: "#1")
  tag: string;
  // Rhino 객체·그룹·블록의 전체 GUID
  id: string;
  // 객체·그룹·블록 이름(없으면 "")
  name: string;
  // 전체 레이어 경로(Group 등 레이어가 없으면 null)
  layer?: string | null;
  // 객체 종류(예: "Brep", "Extrusion", "Group", "Block")
  kind: string;
};

type LabelsLegend = {
  // 적용된 최대 배지 수(기본 50, 최대 200)
  max_labels: Integer;
  // 근평면·활성 클리핑 평면·(불투명 뷰의) Z-Buffer 가림 필터를 통과한 가시 레이블 후보 수
  total: Integer;
  // 실제로 이미지에 그린 배지 수
  shown: Integer;
  // 상한·스캔 상한 또는 겹침 방지로 일부 가시 후보가 생략되었는지 여부
  truncated: boolean;
  // 이미지 위 배지(#1..#N)와 1:1로 대응하는 범례 목록
  entries: LabelLegendEntry[];
};

declare const tools: {
  mcp__rhino__capture_03_current_view(args: {
    connection_id: string;
    // 레이블 확장 깊이 1..8. · 기본값 1
    depth?: Integer;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
    // 임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.
    file_name?: string;
    // true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).
    include_image?: boolean;
    // 이미지 크기와 픽셀 기준 토큰 추정치 포함.
    include_usage?: boolean;
    // target_ids가 필요하며 확대 전에 격리.
    isolate?: boolean;
    // true면 화면을 보며 객체 GUID를 바로 식별하는 GUID 태그 시각(vision) 캡처로 동작한다. 활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림(Wireframe/X-Ray/Ghosted 제외)을 반영해 가시 형상 표면에 번호 배지(#1, #2, ...)를 전역 분산 배치하고 labels_legend(GUID·이름·레이어·종류)를 반환한다. 솔리드·그룹·블록을 참조 커브·보조 객체보다 우선한다. 기본 false.
    labels?: boolean;
    // labels=true일 때 표시할 최대 배지 수(1..200). 화면 그리드 분산 선택으로 구역별 대표 부재를 고른다. 생략 시 50.
    max_labels?: Integer | null;
    // temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).
    save_mode?: "temp" | "save";
    // 1..100. · 기본값 75
    scale_percent?: Integer;
    // 선택·확대할 대상 ID를 하나 이상 지정. 생략 시 현재 구도로 캡처. labels=true이면 isolate=false여도 지정 대상이 최우선으로 라벨을 받는다.
    target_ids?: string[] | null;
    // 기본 object. 다른 종류에는 target_ids 필요. block에는 배치 객체 ID, scene에는 Scene ID 사용.
    target_kind?: "object" | "group" | "block" | "holon" | "scene";
    display_mode?: DisplayModeId;
  }): Promise<CallToolResult<{
    error_code?: string;
    // validate, select, isolate, verify_selection, zoom_selected, redraw 중 실패한 단계.
    failed_stage?: string;
    focus_observation?: {
      before_zoom?: FocusCamera;
      after_failure?: FocusCamera;
      // 대상 합집합 경계. 좌표는 문서 단위.
      target_bounds?: { min?: [number, number, number]; max?: [number, number, number] };
      target_bounds_error?: string;
      target_count?: Integer;
      zoom_bounding_box?: boolean | null;
      zoom_extents_selected?: boolean | null;
    };
    // 저장과 PNG 전달은 별개로 확인.
    image_file?: CaptureFile;
    // labels=true일 때 시각(vision) 이미지 위 번호 배지(#1..)와 Rhino 객체 GUID·이름·레이어·종류를 연결하는 GUID 태그 범례.
    labels_legend?: LabelsLegend;
    message?: string;
    // null이면 뷰 변경 적용을 확인하지 못한 상태.
    mutation_applied?: boolean | null;
    // true면 현재 Rhino 상태를 확인한 뒤 다음 작업을 결정.
    requires_reconciliation?: boolean;
    status?: string;
    usage?: CaptureUsage;
    warnings?: string[];
    view_change?: {
      display_mode_changed?: boolean | null;
      // Unisolate로 가시성을 복구. 카메라와 선택은 별도로 확인.
      isolated?: boolean | null;
      selection_changed?: boolean | null;
      // bounding_box는 기본 확대 실패 후 대상 경계로 확대한 경우.
      zoom_method?: "selected" | "bounding_box";
      // 선택 확대 또는 대체 경계 확대를 완료하면 true.
      zoom_selected?: boolean | null;
    };
  }>>;
};
```

**입력 제약**

```json
{
  "/depth": {"minimum": 1, "maximum": 8},
  "/max_labels": {"minimum": 1, "maximum": 200},
  "/scale_percent": {"minimum": 1, "maximum": 100}
}
```

### capture_04-defined_view

Named View는 저장된 카메라의 실제 종횡비 그대로 캡처하며(왜곡 방지를 위해 `scale_percent`로만 균일 배율 조정), `labels=true`를 켜면 가시 형상 표면에 번호 배지(#1..)와 GUID 매핑(`labels_legend`)을 함께 제공하는 GUID 태그 시각(vision) 캡처로 동작한다(근평면·활성 클리핑 평면·불투명 뷰 Z-Buffer 가림 반영, 전역 분산 배치). Layout은 용지와 Detail의 인쇄 설정을 사용하므로 표시 모드·Detail 레이블을 생략한다.

Layout은 현재 탭과 관계없이 명시한 시트를 캡처하며, 이미지가 개별 객체의 실제 저장 공간을 증명하지는 않는다. `include_image=false`이거나 클라이언트가 MCP `ImageContent`를 오프로드(`[Resource offloaded to ...]`)하는 경우 반환된 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 Detail이 비어 있거나 잘리지 않았는지 실제 픽셀을 확인한다.

```ts
declare const tools: {
  mcp__rhino__capture_04_defined_view(args: {
    connection_id: string;
    // 기존 이름 또는 ID. 이름은 대소문자 무시 기준으로 하나만 일치해야 한다.
    target: string;
    target_kind: "named_view" | "layout";
    display_mode?: DisplayModeId; // Named View 전용, 기본 Shaded
    // 레이블 깊이 1..8. · 기본값 1
    depth?: Integer;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
    // 임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.
    file_name?: string;
    // true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).
    include_image?: boolean;
    // 이미지 크기와 픽셀 기준 토큰 추정치 포함.
    include_usage?: boolean;
    // Named View 전용. true면 화면을 보며 객체 GUID를 바로 식별하는 GUID 태그 시각(vision) 캡처로 동작한다. 활성 클리핑 평면·근평면·불투명 뷰 Z-Buffer 가림(Wireframe/X-Ray/Ghosted 제외)을 반영해 가시 형상 표면에 번호 배지(#1, #2, ...)를 전역 분산 배치하고 labels_legend(GUID·이름·레이어·종류)를 반환한다. 솔리드·그룹·블록을 참조 커브·보조 객체보다 우선한다. 기본 false.
    labels?: boolean;
    // Named View에서 labels=true일 때 표시할 최대 배지 수(1..200). 화면 그리드 분산 선택 적용. 생략 시 50.
    max_labels?: Integer | null;
    // temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).
    save_mode?: "temp" | "save";
    // 1..100 범위의 상한. 전달 용량에 맞춰 더 작아질 수 있다. · 기본값 75
    scale_percent?: Integer;
  }): Promise<CallToolResult<{
    error_code?: string;
    image_file?: CaptureFile;
    // Named View에서 labels=true일 때 시각(vision) 이미지 위 번호 배지(#1..)와 Rhino 객체 GUID·이름·레이어·종류를 연결하는 GUID 태그 범례.
    labels_legend?: LabelsLegend;
    message?: string;
    status?: string;
    usage?: CaptureUsage;
    warnings?: string[];
  }>>;
};
```

**입력 제약**

```json
{
  "/depth": {"minimum": 1, "maximum": 8},
  "/max_labels": {"minimum": 1, "maximum": 200},
  "/scale_percent": {"minimum": 1, "maximum": 100}
}
```

### capture_05-zoom_image

이미 저장된 캡처 PNG/JPG/WebP/BMP 또는 PDF 도면의 특정 구간을 Rhino 재캡처나 전체 페이지 PNG 변환 없이 로컬에서 바로 잘라 확인한다. PDF는 선택한 영역만 벡터 크롭 렌더링하며, 래스터 이미지는 강제 업스케일 없이 원본 픽셀을 유지한다. `regions`로 여러 부위를, `pages`로 여러 PDF 페이지를 1장 합본으로 묶어 볼 수도 있다. `include_image=false`이거나 클라이언트가 MCP `ImageContent`를 오프로드(`[Resource offloaded to ...]`)하는 경우 반환된 `image_file.path`(`output_path`) 또는 오프로드된 PNG 파일을 이미지 읽기 도구로 직접 열어 실제 픽셀을 확인한다.

```ts
declare const tools: {
  mcp__rhino__capture_05_zoom_image(args: {
    connection_id: string;
    // 프로젝트 루트 기준 상대 이미지·도면 경로(PNG/JPG/WebP/BMP/PDF).
    image_path: string;
    // 정규화 크롭 좌표 `[x0, y0, x1, y1]` (0.0..1.0, `x0 < x1`, `y0 < y1`). `region`·`regions`와 동시 지정 불가.
    crop_box?: [number, number, number, number] | null;
    // PDF 렌더링 해상도(72..600). PDF가 아니면 지정 불가. 생략·null이면 단일 전체=150, 확대 크롭=300, `pages` 다중 썸네일=120.
    dpi?: Integer | null;
    // 임시 폴더 대신 지정 파일명(.png)으로 저장할 때 지정.
    file_name?: string;
    // `true`면 A1~D4 4x4 좌표 격자를 겹쳐 표시해 다음 크롭 좌표를 쉽게 정할 수 있다. · 기본값 false
    grid_overlay?: boolean;
    // true면 MCP ImageContent(base64)도 함께 반환. 기본 false(경로 반환 후 view_image 권장).
    include_image?: boolean;
    // 반환 PNG의 최대 가로·세로 픽셀(256..2048). · 기본값 1280
    max_dimension?: Integer;
    // 확인할 1-based PDF 페이지 번호(1 이상). PDF가 아니면 지정 불가. `pages`와 동시 지정 불가. 생략·null이면 PDF 기본값 1.
    page?: Integer | null;
    // 1..16개 PDF 페이지 썸네일을 1장 합본으로 패킹(`page`·`crop_box`·`region`·`regions`와 동시 지정 불가).
    pages?: Integer[] | null;
    // 미리 정해진 영역 프리셋. `crop_box`·`regions`와 동시 지정 불가. 모두 생략하면 `"full"`.
    region?: RegionPreset | null;
    // 1..9개 영역을 1장 합본으로 패킹. 각 항목은 crop_box 또는 region(상호 배타)과 선택적 label 지정.
    regions?: CaptureZoomRegion[] | null;
    // temp(기본·단순 확인용) 또는 save(중간·최종 결과물을 Plan captures/에 보관).
    save_mode?: "temp" | "save";
  }): Promise<CallToolResult<{
    status: "executed" | "error";
    crop_pixels?: [Integer, Integer, Integer, Integer];
    effective_dpi?: number;
    elapsed_ms?: Integer;
    error_code?: string;
    grid_overlay?: boolean;
    image_file?: CaptureFile;
    message?: string;
    normalized_box?: [number, number, number, number];
    output_size?: [Integer, Integer];
    page?: Integer;
    page_count?: Integer;
    pages?: Integer[];
    render_dpi?: Integer;
    source_path?: string;
    source_size?: [Integer, Integer];
    tiles?: Array<{
      index: Integer;
      page?: Integer;
      label: string;
      crop_pixels: [Integer, Integer, Integer, Integer];
      effective_dpi?: number;
      normalized_box: [number, number, number, number];
      tile_size: [Integer, Integer];
    }>;
  }>>;
};
```

**입력 제약**

```json
{
  "/crop_box": {"minItems": 4, "maxItems": 4},
  "/dpi": {"minimum": 72, "maximum": 600},
  "/max_dimension": {"minimum": 256, "maximum": 2048},
  "/page": {"minimum": 1},
  "/regions/anyOf/0": {"minItems": 1, "maxItems": 9},
  "/regions/anyOf/0/items/anyOf/0/properties/label": {"maxLength": 64},
  "/regions/anyOf/0/items/anyOf/1/properties/label": {"maxLength": 64}
}
```

## view

### view_01-manipulate

활성 원근 모델 뷰를 조작하거나 저장된 원근 Named View로 복원한다. `rotate`는 mode와 0이 아닌 yaw_deg/pitch_deg, `zoom`은 양수 factor, `set_camera`는 절대 camera_location/camera_target(선택 camera_up, lens_mm), `move`는 수평 기준 forward/right 및 Z축 up 상대 이동, `restore_named_view`는 named_view 이름 또는 GUID를 사용한다. 결과는 capture_03-current_view tool에 대상 없이 호출해 확인한다.

조작하는 것은 현재 뷰이며, 객체가 속한 ModelSpace 또는 Layout의 PageSpace는 바뀌지 않는다.

```ts
declare const tools: {
  mcp__rhino__view_01_manipulate(args: ConditionalInput<{
    connection_id: string;
    // look은 카메라 위치 고정. orbit은 타깃과 카메라 거리 고정.
    mode: "look" | "orbit";
    operation: "rotate";
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
    // 주면 현재 활성 뷰포트 ID와 일치해야 한다.
    expected_viewport_id?: string;
    // yaw_deg 적용 후 상대 상하 회전(도). 양수는 위, 기본 0.
    pitch_deg?: number;
    // 상대 좌우 회전(도). 양수는 오른쪽, 기본 0. 두 각도 중 하나는 0이 아니어야 하며 수직 회전은 거부.
    yaw_deg?: number;
  } | {
    connection_id: string;
    // 0보다 큰 유한 배율. 2는 2배 확대, 0.5는 절반으로 축소.
    factor: number;
    operation: "zoom";
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
    // 주면 현재 활성 뷰포트 ID와 일치해야 한다.
    expected_viewport_id?: string;
  } | {
    connection_id: string;
    // 절대 카메라 위치 [x, y, z] (문서 단위).
    camera_location: [number, number, number];
    // 절대 카메라 타깃 [x, y, z] (문서 단위).
    camera_target: [number, number, number];
    operation: "set_camera";
    // 선택적 카메라 상향 벡터 [x, y, z] (기본 [0, 0, 1]).
    camera_up?: [number, number, number];
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
    // 주면 현재 활성 뷰포트 ID와 일치해야 한다.
    expected_viewport_id?: string;
    // 선택적 35mm 환산 렌즈 초점거리(mm, 양수).
    lens_mm?: number;
  } | {
    connection_id: string;
    operation: "move";
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
    // 주면 현재 활성 뷰포트 ID와 일치해야 한다.
    expected_viewport_id?: string;
    // 시선 수평 투영 방향 이동 거리(문서 단위, 기본 0).
    forward?: number;
    // 수평 우측 이동 거리(문서 단위, 기본 0).
    right?: number;
    // 수직(+Z) 이동 거리(문서 단위, 기본 0).
    up?: number;
  } | {
    connection_id: string;
    // 복원할 원근 Named View의 이름 또는 GUID.
    named_view: string;
    operation: "restore_named_view";
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
    // 주면 현재 활성 뷰포트 ID와 일치해야 한다.
    expected_viewport_id?: string;
  }>): Promise<CallToolResult<{
    status: "executed" | "error";
    aspect_ratio?: number | null;
    camera_location?: [number, number, number];
    camera_target?: [number, number, number];
    error_code?: string;
    message?: string;
    mutation_applied?: boolean | null;
    requires_reconciliation?: boolean;
    viewport_id?: string;
    viewport_size?: [Integer, Integer];
    warnings?: string[];
  }>>;
};
```

**입력 제약**

```json
{
  "/factor": {"exclusiveMinimum": 0},
  "/lens_mm": {"exclusiveMinimum": 0}
}
```

### view_02-save_named_view

현재 또는 지정한 모델 뷰포트를 문서의 Named View로 저장·갱신하거나 기존 Named View를 삭제한다.

```ts
declare const tools: {
  mcp__rhino__view_02_save_named_view(args: {
    connection_id: string;
    // 저장·갱신 또는 삭제할 Named View 이름(1..120자).
    name: string;
    // true이면 같은 이름의 기존 Named View를 덮어쓴다. · 기본값 true
    overwrite?: boolean;
    // true이면 해당 이름의 Named View를 삭제한다. · 기본값 false
    delete?: boolean;
    // 저장할 모델 뷰포트 GUID. 생략 시 활성 모델 뷰포트를 사용하며 delete=true일 때는 지정 불가.
    viewport_id?: string;
    // 선택적 목표 화면비(width/height, 0.5~2.5). 패널로 뷰포트가 좁아진 상태에서도 정상 비율 Named View로 저장할 때 지정(예: A4 가로 1.414, 1.5, 1.778). delete=true일 때는 지정 불가.
    aspect_ratio?: number | null;
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    status: "executed" | "error";
    action?: "created" | "updated" | "deleted";
    aspect_ratio?: number;
    deleted?: boolean;
    error_code?: string;
    message?: string;
    mutation_applied?: boolean | null;
    named_view_id?: string;
    name?: string;
    overwritten?: boolean;
    requires_reconciliation?: boolean;
    source_viewport_size?: [Integer, Integer];
    viewport_id?: string;
    viewport_size?: [Integer, Integer];
  }>>;
};
```

**입력 제약**

```json
{
  "/name": {"minLength": 1, "maxLength": 120},
  "/aspect_ratio": {"minimum": 0.5, "maximum": 2.5}
}
```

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
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
    // 기존 감사 대상 정의의 `ALMOND_IN_` 포트 이름과 `input_ports`의 타입·단위·필수 조건을 사용한다.
    inputs: Record<string, number | string | boolean | number[] | string[] | { guids: string[] }>;
    // 확률적 정의에만 정수 시드 사용
    seed?: Integer | null;
    // 솔버 시간 한도(초). 0 초과, 600 이하. · 기본값 60.0
    timeout_s?: number;
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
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
  }): Promise<CallToolResult<{
    error_code?: string;
    message?: string;
    recipes?: (RecipeSummary & RecipeFields & { recipe_id: string; projection?: string | null })[];
  }>>;
};
```

### drawing_06-generate_plan_section

클리핑 평면에서 도면을 생성·갱신·이동한다. 단면 계산에 첨부 참조 파일의 모델 형상을 포함하거나 제외할 수 있다. Update는 기존 위치를 유지하고 Move는 원점만 바꾼다. points는 클리핑 GUID별 문서 단위 절대 좌표다. 일부 클리핑만 끝날 수 있으므로 cuts와 unconfirmed_clipping_ids를 확인한다. Move에서는 모든 클리핑의 새 원점을 지정한다.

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
  section_width_source?: "source" | "output_layer";  // 기본 source(원본 선폭), output_layer는 D::PlanSection::Section 선폭. Update 시 선폭이 다시 계산되므로 가독성을 확인.
};

type PlanSectionSources = {
  // true: 첨부 참조 형상 포함. false: 제외. 생략하면 Create는 제외, Update는 기존 설정 유지.
  include_attachments?: boolean;
};

declare const tools: {
  mcp__rhino__drawing_06_generate_plan_section(args: {
    connection_id: string;
    // 절단 위치를 지정하는 클리핑 평면 Rhino 객체 UUID(최소 1개, 중복은 한 번만 처리). inspect_03-get_document_context tool(sections=["clipping_planes"]) 또는 inspect_02-get_objects tool(filters={"object_type": "ClippingPlane"})로 조회한다.
    clipping_ids: string[];
  } & (
    | { operation: "Create"; points?: Record<string, DrawingPoint> } & PlanSectionStyle & PlanSectionSources
    | { operation: "Update"; points?: never } & PlanSectionStyle & PlanSectionSources
    | { operation: "Move"; points: Record<string, DrawingPoint>; include_attachments?: never }
  )): Promise<CallToolResult<{
    error_code?: string;
    message?: string;
    next_step_guide?: string;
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
    status?: "executed" | "partial" | "cancelled" | "timeout" | "error";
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

### drawing_07-export_layouts_pdf

현재 문서의 Layout(RhinoPageView)을 탭 순서 또는 지정한 목록으로 일괄 PDF로 내보낸다(기본 전체 시트 래스터 출력 `raster_mode=true`, 300 dpi). 각 페이지의 용지 크기(mm)·방향·Detail 수와 빈 Detail 경고를 함께 반환한다.

```ts
declare const tools: {
  mcp__rhino__drawing_07_export_layouts_pdf(args: {
    connection_id: string;
    // `.rhinobeyond/produced/` 또는 `.rhinobeyond/tmp/` 내부의 .pdf 저장 경로. 상대경로는 활성 Plan 폴더(미지정 시 `.rhinobeyond/tmp/exports/`) 기준. 생략 시 활성 Plan/연결 임시 폴더에 저장.
    output_path?: string;
    // 내보낼 Layout 이름 목록(layout_ids와 동시 지정 불가).
    layout_names?: string[] | null;
    // 내보낼 Layout MainViewport GUID 목록(layout_names와 동시 지정 불가).
    layout_ids?: string[] | null;
    // true이면 전체 페이지를 래스터(300 dpi)로 출력(기본값 true). false이면 벡터 출력(음영 Detail은 Rhino가 자동 래스터화).
    raster_mode?: boolean;
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    byte_size?: Integer;
    error_code?: string;
    message?: string;
    output_path?: string;
    page_count?: Integer;
    pages?: Array<{
      detail_count?: Integer;
      empty_detail_warnings?: string[];
      height_mm?: number;
      layout_id?: string;
      layout_name?: string;
      orientation?: "landscape" | "portrait";
      width_mm?: number;
    }>;
    raster_mode?: boolean;
    sha256?: string;
    status?: "executed" | "error";
    warnings?: string[];
  }>>;
};
```

**입력 제약**

```json
{
  "/layout_ids": {"minItems": 1, "uniqueItems": true},
  "/layout_names": {"minItems": 1, "uniqueItems": true}
}
```

### drawing_08-resolve_plan_section_sources

PlanSection 2D 도면 객체의 `UserDictionary["ps:sources"]`를 읽어 현재 문서의 살아 있는 3D 원본 객체 GUID·이름·레이어와 누락된 원본 GUID를 조회하고, 요청 시 Rhino에서 선택한다.

```ts
declare const tools: {
  mcp__rhino__drawing_08_resolve_plan_section_sources(args: {
    connection_id: string;
    // 조회할 PlanSection 2D 도면 객체 GUID 1..4096개.
    object_ids: string[];
    // true이면 찾은 3D 원본 객체를 Rhino에서 선택한다. · 기본값 false
    select?: boolean;
    // 주면 현재 문서의 모델 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    drawing_object_count?: Integer;
    error_code?: string;
    message?: string;
    missing_source_ids?: string[];
    selected?: boolean;
    source_object_ids?: string[];
    sources?: Array<{
      layer_path?: string;
      name?: string;
      object_id?: string;
      source_paths?: string[];
    }>;
    status?: "executed" | "error";
  }>>;
};
```

**입력 제약**

```json
{
  "/object_ids": {"minItems": 1, "maxItems": 4096, "uniqueItems": true}
}
```

### drawing_09-manage_layout

Rhino Layout 페이지를 생성·수정·삭제한다. 작업은 Rhino Undo 기록으로 감싸며, 용지 크기·방향과 최종 레이아웃 메타데이터를 반환한다.

```ts
declare const tools: {
  mcp__rhino__drawing_09_manage_layout(args: {
    connection_id: string;
    // 수행할 작업.
    operation: "create" | "update" | "delete";
    // 대상 Layout의 메인 뷰포트 GUID. update/delete에서 지정.
    layout_id?: string;
    // 대상 Layout 이름(create에서는 생성 이름).
    layout_name?: string;
    // update 시 새 Layout 이름.
    new_name?: string;
    // ISO 용지 규격 프리셋(생략 시 기본 A4). width_mm/height_mm와 동시에 지정할 수 없다.
    paper_preset?: "A4" | "A3" | "A2" | "A1" | "A0" | null;
    // 용지 방향.
    orientation?: "landscape" | "portrait" | null;
    // 사용자 지정 용지 너비(mm). height_mm와 함께 지정.
    width_mm?: number | null;
    // 사용자 지정 용지 높이(mm). width_mm와 함께 지정.
    height_mm?: number | null;
    // 생략 시 연결의 저장 문서 경로를 사용.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    status?: "executed" | "error";
    layout_id?: string;
    layout_name?: string;
    width_mm?: number;
    height_mm?: number;
    orientation?: "landscape" | "portrait";
    error_code?: string;
    message?: string;
    next_step_guide?: string;
    mutation_state?: string;
  }>>;
};
```

### drawing_10-manage_detail

Layout 위의 Detail 뷰포트를 생성·수정·삭제한다. 용지 경계(mm)·축척·Named View·표시 모드·클리핑 평면·잠금 상태를 Rhino Undo 기록 안에서 적용하고 갱신된 Detail 메타데이터를 반환한다. `create`에서 `clipping_plane_ids`가 비어 있지 않고 `display_mode`를 생략하면 설치된 `AGENT_Section`을 사용할 수 있으면 자동 적용한다. 사용할 수 없으면 Rhino 기본 모드를 유지하고 경고를 반환한다. PlanSection 2D 도면에는 해당 문서에서 사용 가능한 Recipe 표시 모드 이름 또는 ID를 지정한다.

```ts
declare const tools: {
  mcp__rhino__drawing_10_manage_detail(args: {
    connection_id: string;
    // 수행할 작업.
    operation: "create" | "update" | "delete";
    // 대상 Layout의 ID 또는 이름.
    layout_target: string;
    // 대상 Detail 객체 GUID. update/delete에서 필수.
    detail_id?: string;
    // 용지 단위(mm) Detail 경계 [x_min, y_min, x_max, y_max].
    bounds_mm?: [number, number, number, number] | null;
    // 축척 분모(예: 1:50이면 50). 평행 투영 Detail에서 적용.
    scale?: number | null;
    // 적용할 Named View 이름 또는 ID.
    named_view?: string;
    // 적용할 표시 모드 이름 또는 ID. PlanSection 2D는 해당 문서에 설치된 Recipe 표시 모드, 비-PlanSection 클리핑/3D는 `AGENT_Section` 권장(`create`에서 `clipping_plane_ids` 지정 시 사용 가능한 경우 자동 적용).
    display_mode?: string;
    // Detail에 적용할 클리핑 평면 GUID 목록. []이면 Detail의 모든 클리핑을 해제.
    clipping_plane_ids?: string[] | null;
    // Detail 투영 잠금 여부.
    locked?: boolean | null;
    // 생략 시 연결의 저장 문서 경로를 사용.
    expected_model_path?: string;
  }): Promise<CallToolResult<{
    status?: "executed" | "error";
    default_display_mode_applied?: string;
    layout_id?: string;
    layout_name?: string;
    detail_id?: string;
    scale?: number | null;
    projection?: string;
    display_mode?: string | null;
    locked?: boolean;
    clipping_plane_ids?: string[];
    bounds_mm?: [number, number, number, number] | null;
    camera_target?: [number, number, number] | null;
    camera_direction?: [number, number, number] | null;
    error_code?: string;
    message?: string;
    next_step_guide?: string;
    mutation_state?: string;
    warnings?: string[];
  }>>;
};
```

## asset

### asset_00-search_list

2D 자산·3D 모델의 이름, 분류, 체적을 조회한다. 검색어가 비어 있으면 전체 목록을 조회한다. `query`가 정확한 ID면 해당 자산을 찾고, 일반 검색은 모든 검색어가 일치하는 결과를 반환한다. 최대 치수를 지정한 축에는 확인 가능한 등록 치수가 있어야 한다. `next_offset`이 있으면 같은 조건으로 다음 페이지를 요청한다. 상세 정보는 목록의 `name`을 asset_01-get tool에 전달해 조회한다.

저장된 도면 파일과 SVG 리소스 주소를 보려면 `asset_id`만 전달한다.

```ts
type AssetSearchFilters = {
    asset_id?: never;
    // 3D 원본만 있거나 2D 도면이 파생된 모델은 3d. · 기본값 "all"
    asset_dimension?: "2d" | "3d" | "all";
    // 대소문자를 구분하지 않는 정확 일치. 빈 값은 전체 분류. 입력 도움말에 현재 등록된 분류를 표시한다.
    category?: string;
    // 페이지당 1~100개. · 기본값 10
    limit?: Integer;
    // mm. 양수일 때 필터 적용. · 기본값 0
    max_depth_mm?: number;
    // mm. 양수일 때 필터 적용. · 기본값 0
    max_height_mm?: number;
    // mm. 양수일 때 필터 적용. · 기본값 0
    max_width_mm?: number;
    // 페이지의 시작 위치(0부터). · 기본값 0
    offset?: Integer;
    // ID·이름·제품·설명·시리즈·분류·재료·태그·도면 역할 등을 공백으로 나눈 검색어로 부분 검색. 대소문자를 구분하지 않음.
    query?: string;
};

type AssetDrawingLookup = {
    // 저장 도면 패키지 조회용 정확한 ID.
    asset_id: string;
    asset_dimension?: never;
    category?: never;
    limit?: never;
    max_depth_mm?: never;
    max_height_mm?: never;
    max_width_mm?: never;
    offset?: never;
    query?: never;
};

type AssetError = {
  error_code: string;
  message: string;
  next_step_guide?: string;
};

declare const tools: {
  mcp__rhino__asset_00_search_list(args: ConditionalInput<{ connection_id: string } & (AssetSearchFilters | AssetDrawingLookup)>): Promise<CallToolResult<
    | {
        assets: {
          name: string;
          category: string;
          // 등록된 폭·깊이·높이를 곱한 외접 체적(m³). 미기록 자산은 null.
          volume_m3: number | null;
        }[];
        total: Integer;
        next_offset: Integer | null;
        // 목록의 name을 asset_01-get tool에 전달해 자산에 맞는 다음 작업을 확인한다.
        next_step_guide: string;
      }
    | {
        // 관리형은 프로젝트 상대 경로. 다른 드라이브의 라이브러리는 절대 경로.
        package_dir: string;
        manifest: Record<string, unknown>;
        plan_svg_uri: string;
      }
    | AssetError
  >>;
};
```

**입력 제약**

```json
{
  "/limit": {"minimum": 1, "maximum": 100},
  "/max_depth_mm": {"minimum": 0},
  "/max_height_mm": {"minimum": 0},
  "/max_width_mm": {"minimum": 0},
  "/offset": {"minimum": 0}
}
```

### asset_01-get

모델·2D 자산의 등록 정보와 파일 보유 상태를 조회한다. 해당 자산의 SVG와 DXF 파일이 모두 있으면 `2d_ready`가 `true`이고, 3DM 파일이 있으면 `3d_ready`가 `true`다. 각 조건을 충족하지 않으면 해당 값은 `false`다.

목록에 표시된 전체 이름 또는 정확한 ID로 조회한다. 이름은 앞뒤 공백을 제거한 뒤 대소문자를 구분하지 않고 비교한다. 이름이 여러 자산에 일치하면 후보의 ID를 반환한다.

`next_step_guide`는 반환된 `asset_id`를 어느 도구에 전달할지 안내한다. 배치 가능한 모델·도면은 asset_02-place tool을 사용하며 3D는 ModelSpace와 Floor, 2D는 지정 공간과 PageSpace에만 Layout MainViewport ID를 안내한다. PAT 해치 패턴은 drawing_04-import_hatches tool을 사용한다. 먼저 원본 변환·등록이나 갱신이 필요하면 그 절차를 안내한다.

```ts
type ModelAsset = {
  asset_id: string;
  name: string;
  product?: string;
  category?: string;
  variant?: string;
  asset_dimension?: "2d" | "3d";
  match_status?: string;  // 자산에 기록된 치수·형상 일치 정보.
  source_only?: boolean;
  model_status?: string;
  verification_issue?: string;
  "2d_ready": boolean;
  "3d_ready": boolean;
  conversion_target?: "3dm";
  dimensions_mm?: Record<string, number>;
  // 등록된 폭·깊이·높이를 곱한 외접 체적(m³). 미기록 자산은 null.
  volume_m3: number | null;
  drawing_roles?: string[];
  description?: string;
  tag?: string[];
};

declare const tools: {
  mcp__rhino__asset_01_get(args: { connection_id: string } & (
    | { name: string; asset_id?: never }
    | { asset_id: string; name?: never }
  )): Promise<CallToolResult<
    | {
        asset: ModelAsset;
        // 자산에 맞는 배치, 해치 가져오기, 원본 변환·등록 또는 갱신 절차.
        next_step_guide?: string;
      }
    | (AssetError & {
        error_code: "asset_name_ambiguous";
        matches: { asset_id: string; name: string; category: string }[];
      })
    | (AssetError & { matches?: never })
  >>;
};
```

### asset_02-place

모델·2D 도면을 Rhino 문서에 블록으로 배치. 3DM은 원본에 연결되며 정의를 갱신하면 같은 정의를 사용하는 기존 배치에 반영. 3D 배치의 층은 블록 인스턴스에 저장.

`space`를 반드시 지정한다. 3D는 ModelSpace 전용이며 2D는 두 공간을 지원한다. 지정 공간의 좌표·문서 단위를 그대로 쓰며 현재 탭을 목적지로 쓰거나 Detail을 통해 변환하지 않는다. 응답은 같은 객체 ID에서 확인한 `space`와 PageSpace의 `layout_id`를 반환한다.

원본 변환·등록이나 asset_03-refresh tool 실행이 먼저 필요하면 `next_step_guide`에 해당 절차를 반환한다.

PAT 해치 패턴이면 문서를 변경하기 전에 `error_code: "asset_requires_hatch_import"`를 반환한다. `next_step_guide`는 같은 `asset_id`로 drawing_04-import_hatches tool을 호출하도록 안내한다.

```ts
declare const tools: {
  mcp__rhino__asset_02_place(args: ConditionalInput<{
    connection_id: string;
    // asset_01-get tool이 반환한 asset_id.
    asset_id: string;
    // 3D 자산에만 필수. 미정이면 "" 입력. 2D 자산은 생략.
    floor?: string;
    // 월드 Z축 기준. · 기본값 0
    rotation_degrees?: number;
    // 균일 배치 축척(0 초과 100 이하). PageSpace에서 1은 페이지 단위로 환산한 원래 크기. · 기본값 1
    scale?: number;
    // 원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0
    x?: number;
    // 원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0
    y?: number;
    // 원본 기준점의 지정 공간 좌표(해당 문서 단위). · 기본값 0
    z?: number;
  } & PlacementDestination>): Promise<CallToolResult<(
    | ({
        status: "executed";
        // 삽입한 블록 GUID. ModelSpace 배치만 inspect_02-get_objects tool에서 재사용한다.
        rhino_guid: string;
      } & PlacementDestination)
    | ({ status: "error"; rhino_guid?: string } & AssetError)
  ) & {
    definition_refreshed?: boolean;
    affected_existing_instances?: Integer;
    // null이면 변경 적용 여부 미확인.
    mutation_applied?: boolean | null;
    // unknown·partial이면 문서에 변경이 남아 있을 수 있음.
    mutation_state?: string;
    // 부분 적용 확인에 사용하는 Rhino 객체 GUID.
    imported_guids?: string[];
    // 배치 전에 원본을 변환해 등록해야 하는 형식.
    conversion_target?: "3dm";
    // true이면 Rhino 문서의 실제 변경 상태를 확인. 자동 재실행 금지.
    requires_reconciliation?: boolean;
  }>>;
};
```

**입력 제약**

```json
{
  "/scale": {"exclusiveMinimum": 0, "maximum": 100}
}
```

### asset_03-refresh

등록된 3DM을 편집한 뒤 저장하면, 이 도구가 그 파일을 기준으로 라이브러리의 치수와 도면을 다시 발행한다. 재질과 객체·블록의 표시 상태를 보존해 기존 등록 경로에 저장하고, 전체 형상에서 Top 평면 실루엣을 추출한다. 등록 3DM과 같은 이름의 실물 크기 mm DXF와 1:50 SVG를 각각 1개 발행하며 이전 도면을 보존한다. 내부 가시선과 은선은 그리지 않는다.

갱신할 때 계측한 폭·깊이·높이(mm)를 곱하고 10억으로 나눠 `volume_m3`를 다시 계산한다.

열린 Rhino 문서에 이미 배치된 블록은 그 문서의 연결 정의를 갱신할 때 새 형상을 표시한다. 각 인스턴스의 위치·회전·축척과 배치 당시 메타데이터는 유지된다.

```ts
type AssetPublicationResult =
  | {
      status: "executed";
      model_path: string;
      package_dir: string;
    }
  | ({ status: "error" } & AssetError & (
      | { registration_applied?: false; live_index_refreshed?: never; requires_reconciliation?: never }
      | { registration_applied: true; live_index_refreshed: false; next_step_guide: string; requires_reconciliation?: never }
      | {
          registration_applied: null;
          requires_reconciliation: true;
          next_step_guide: string;
          live_index_refreshed?: never;
        }
    ));

declare const tools: {
  mcp__rhino__asset_03_refresh(args: {
    connection_id: string;
    asset_id: string;
  }): Promise<CallToolResult<AssetPublicationResult>>;
};
```

**입력 제약**

```json
{
  "/asset_id": {"minLength": 1, "maxLength": 100, "not": {"pattern": "[^A-Za-z0-9._-]|^\\.{1,2}$"}}
}
```

### asset_04-register

완성한 3DM을 이름, ID, 분류와 함께 등록한다. 입력 도움말은 현재 등록된 분류를 추천한다. 분류는 자유롭게 입력하고, 대소문자만 다른 기존 분류가 있으면 기존 표기를 사용한다. 새 분류는 등록이 발행되면 목록에 추가된다.

입력 파일을 준비할 때 Python `rhino3dm`으로 포함할 부재를 표시한 3DM을 저장하고 다시 열어 검토할 수 있다. 이 도구는 입력한 3DM의 표시 상태를 보존한다.

재질과 객체·블록의 표시 상태를 보존하고 전체 형상에서 치수와 Top 평면 실루엣을 추출한다. 계측한 폭·깊이·높이(mm)를 곱하고 10억으로 나눠 외접 체적 `volume_m3`를 기록한다. 등록 3DM과 같은 기본 이름으로 실물 크기 mm DXF와 1:50 SVG를 각각 1개 저장한다. 내부 가시선과 은선은 그리지 않는다. 3DM은 최대 100 MB, 파생 메시는 최대 250,000개 삼각형이다. 등록 결과는 asset_01-get tool에서 확인한다.

같은 ID가 이미 등록되어 있고 `replace_existing`이 `false`면 `error_code: "asset_id_already_exists"`를 반환한다.

```ts
declare const tools: {
  mcp__rhino__asset_04_register(args: {
    connection_id: string;
    // 영문·숫자·점·밑줄·하이픈 1~100자. 점 한 개와 두 개는 사용 불가.
    asset_id: string;
    name: string;
    // 관리형은 프로젝트 상대 경로, 독립 실행은 절대 경로.
    source_3dm: string;
    // 비어 있지 않은 분류명. 입력 도움말에 현재 등록된 분류를 표시한다.
    category: string;
    description?: string;
    // 기존 준비 작업의 검토 기록을 연결할 job_dir. 검토한 ID·이름·3DM이 일치해야 한다. 관리형은 프로젝트 상대 경로, 독립 실행은 절대 경로.
    preparation_job?: string;
    // true일 때만 같은 ID의 기존 자산 교체. · 기본값 false
    replace_existing?: boolean;
    source_url?: string;
    tags?: string[] | null;
  }): Promise<CallToolResult<AssetPublicationResult>>;
};
```

**입력 제약**

```json
{
  "/asset_id": {"minLength": 1, "maxLength": 100, "not": {"pattern": "[^A-Za-z0-9._-]|^\\.{1,2}$"}},
  "/name": {"pattern": "\\S", "maxLength": 300},
  "/category": {"pattern": "\\S", "maxLength": 100},
  "/description": {"maxLength": 4000},
  "/source_url": {"maxLength": 2000},
  "/tags/anyOf/0": {"maxItems": 32},
  "/tags/anyOf/0/items": {"pattern": "\\S", "maxLength": 80}
}
```

## judge

### judge_01-review

OpenGateway `/v1/decisions` 엔드포인트(`sionic-ai/decider-4b` 또는 `sionic-ai/jev-omni`)에 구조화 질문(1~64개)과 선택적 프로젝트 상대 이미지(최대 8장)·프레임(최대 16장)을 전달해 평가한다. 표준 PDF·피드백·뷰포트·보고 감사는 전용 도구(`judge_02-inspect_pdf` ~ `judge_05-audit_claims` tool)를 우선 사용하고, 맞춤 국소 크롭이나 단일 현상 실험 질문이 필요할 때만 호출한다(평면 시트 전체 1장만으로 선 중첩 여부를 묻지 말 것). 반환 확률은 보조 신호이며 최종 시각 판정을 대체하지 않는다.

```ts
type JudgeError = {
  status: "error";
  error_code: string;
  message: string;
  field?: Array<string | Integer>;
};

type JudgeUsage = {
  input_tokens: Integer;
  output_tokens: Integer;
  total_tokens: Integer;
};

type JudgeAggregateUsage = {
  calls: Integer;
  input_tokens: Integer;
  output_tokens: Integer;
  total_tokens: Integer;
};

type JudgeReviewResult =
  | {
      model: string;
      answers: Record<string, unknown>;
      usage: JudgeUsage;
    }
  | JudgeError;

declare const tools: {
  mcp__rhino__judge_01_review(args: {
    connection_id: string;
    // model("sionic-ai/decider-4b" | "sionic-ai/jev-omni"), state, questions(1..64), 선택적 images(프로젝트 상대경로 최대 8개)·videos(최대 1묶음 16프레임)를 담은 요청 객체.
    request: Record<string, unknown>;
  }): Promise<CallToolResult<JudgeReviewResult>>;
};
```

### judge_02-inspect_pdf

제출 PDF의 A4 여부·도면 바운딩박스 점유율·본문 암부 비율·SHA-256 해시를 로컬에서 측정한다. 각 시트의 전체 이미지와 우하단 축척·문자 밀집 영역의 300dpi 크롭을 OpenGateway의 `sionic-ai/jev-omni`에 보내 판독한다. `previous_pdf_path`를 지정하면 시트 순서를 고려해 대응 페이지를 찾고 이전·현재 300dpi 차분 크롭을 함께 보내 벽체 소실·흑화 여부를 점검한다. 영수증의 `evaluated_pages`는 판독 응답을 확인한 페이지다. 직접 확대 확인한 페이지는 `inspected_pages`로 따로 지정한다. 판독 도중 실패하면 영수증을 갱신하지 않으며 PDF를 재출력하면 이전 영수증은 무효다. 확률값만으로 합격·불합격을 판단하지 않는다. `review_queue`의 크롭과 핵심 시트는 capture_05-zoom_image tool 및 이미지 읽기 도구로 직접 확인한다.

```ts
type JudgePdfResult =
  | {
      work_dir: string;
      deterministic_facts: Record<string, unknown>;
      pages: Array<Record<string, unknown>>;
      review_queue: Array<Record<string, unknown>>;
      receipt: Record<string, unknown>;
      version_comparison?: Record<string, unknown>;
      usage: JudgeAggregateUsage;
    }
  | JudgeError;

declare const tools: {
  mcp__rhino__judge_02_inspect_pdf(args: {
    connection_id: string;
    // 검수할 제출 PDF의 프로젝트 상대 경로.
    pdf_path: string;
    // 이전 회차와 회귀 비교할 제출 PDF의 프로젝트 상대 경로.
    previous_pdf_path?: string | null;
    // 생략하거나 null이면 전체를 검사한다. 지정할 때는 1부터 시작하는 페이지 번호를 1~64개 입력한다.
    pages?: Integer[] | null;
    // 에이전트가 실제로 확대 확인을 마친 1-based 페이지 번호 목록(미검수 페이지 대조용).
    inspected_pages?: Integer[] | null;
    // SHA-256 검수 영수증 JSON의 프로젝트 상대 경로.
    receipt_path?: string | null;
    // true이고 receipt_path가 지정되면 현재 PDF 해시와 검사 범위를 영수증 파일에 기록한다. · 기본값 false
    write_receipt?: boolean;
    // true면 레이아웃 기준 시트 이미지를 함께 첨부한다(비교 편향 방지를 위해 기본 비활성). · 기본값 false
    include_benchmark?: boolean;
  }): Promise<CallToolResult<JudgePdfResult>>;
};
```

**입력 제약**

```json
{
  "/pdf_path": {"minLength": 1},
  "/pages/anyOf/0": {"minItems": 1, "maxItems": 64},
  "/pages/anyOf/0/items": {"minimum": 1}
}
```

### judge_03-audit_feedback

피드백 마크업 이미지(PNG/JPG/WebP) 또는 PDF에서 채도(빨강·파랑·주황) 및 원본 대비 픽셀 차분을 클러스터링해 마크업 관심 영역(ROI 최대 6곳)을 누락 없이 추출하고, 기호 성격(삭제 X·긍정 유지·수정 지시·질문)과 손글씨 판독 가능성을 사전 분류한다. `after_path`를 함께 전달하면 동일 좌표의 수정 후 도면 크롭과 1:1 비교해 미반영 의심 항목을 `review_queue`로 반환한다. 모호 판정(`ambiguous_handwriting_or_target`) 또는 미반영 의심 크롭은 capture_05-zoom_image tool 및 이미지 읽기 도구로 직접 열며, 크롭 포함 2회 판독 불가 시 추측 수정 없이 중단·재요청한다.

```ts
type JudgeFeedbackResult =
  | {
      work_dir: string;
      markup_regions: Array<Record<string, unknown>>;
      review_queue: Array<Record<string, unknown>>;
      usage: JudgeAggregateUsage;
    }
  | JudgeError;

declare const tools: {
  mcp__rhino__judge_03_audit_feedback(args: {
    connection_id: string;
    // 피드백 마크업이 표시된 이미지 또는 PDF의 프로젝트 상대 경로.
    feedback_path: string;
    // 마크업 기입 전 원본 이미지 또는 PDF의 프로젝트 상대 경로.
    base_path?: string | null;
    // 피드백 반영 후 수정된 이미지 또는 PDF의 프로젝트 상대 경로.
    after_path?: string | null;
    // feedback_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1
    feedback_page?: Integer;
    // base_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1
    base_page?: Integer;
    // after_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1
    after_page?: Integer;
    // 자동 추출 대신 직접 지정할 정규화 관심 영역 [x0, y0, x1, y1] 목록(최대 6개).
    custom_boxes?: Array<[number, number, number, number]> | null;
  }): Promise<CallToolResult<JudgeFeedbackResult>>;
};
```

**입력 제약**

```json
{
  "/feedback_path": {"minLength": 1},
  "/feedback_page": {"minimum": 1},
  "/base_page": {"minimum": 1},
  "/after_page": {"minimum": 1},
  "/custom_boxes/anyOf/0": {"minItems": 1, "maxItems": 6}
}
```

### judge_04-inspect_view

뷰포트 캡처 또는 평면 시트를 국소 사전 평가한다. `mode="badge_pinpoint"`는 capture_03-current_view tool 또는 capture_04-defined_view tool에서 `labels=true`로 촬영한 이미지와 `labels_legend`를 받아 시각적 결함이 관찰되는 번호 배지와 대응 Rhino 객체 GUID 후보를 순위화한다(capture_02-inspection tool은 `labels=true` 미지원). `mode="plan_zones"`는 평면 활성 영역을 5개 국소 구역(`nw`, `ne`, `sw`, `se`, `core`)으로 분할해 미구획 데드 스페이스·가구 도장 과밀·출입문 누락·회전 간섭 후보를 짚는다. 최종 구축·설계 판단은 반환된 GUID·구역 크롭을 주 에이전트가 모델과 픽셀에서 직접 확인해 확정한다.

```ts
type JudgeViewResult =
  | {
      work_dir: string;
      phenomenon?: string;
      defect_present_probability?: number;
      selected_option?: string;
      selected_probability?: number;
      matched_rhino_object?: Record<string, unknown> | null;
      badge_legibility?: Record<string, unknown>;
      ranked_candidates?: Array<Record<string, unknown>>;
      benchmark_included?: boolean;
      sheet_metrics?: Record<string, unknown>;
      zones?: Array<Record<string, unknown>>;
      review_queue?: Array<Record<string, unknown>>;
      usage: JudgeAggregateUsage;
    }
  | JudgeError;

declare const tools: {
  mcp__rhino__judge_04_inspect_view(args: {
    connection_id: string;
    // 검사할 뷰포트 이미지 또는 PDF 도면의 프로젝트 상대 경로.
    image_path: string;
    // 번호 배지 객체 특정("badge_pinpoint") 또는 평면 5분할 밀도·개구부 점검("plan_zones"). · 기본값 "plan_zones"
    mode?: "badge_pinpoint" | "plan_zones";
    // image_path가 PDF일 때 확인할 1-based 페이지 번호. · 기본값 1
    page?: Integer;
    // badge_pinpoint 모드에서 labels=true 캡처가 반환한 배지 범례 목록(각 항목에 label 번호와 guid 포함).
    labels_legend?: Array<Record<string, unknown>> | null;
    // badge_pinpoint 모드에서 탐색할 구체적 시각 결함 현상 설명. · 기본값 "부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림"
    phenomenon?: string;
    // plan_zones 모드에서 밀도 기준 이미지를 함께 첨부할지 여부. · 기본값 false
    include_benchmark?: boolean;
  }): Promise<CallToolResult<JudgeViewResult>>;
};
```

**입력 제약**

```json
{
  "/image_path": {"minLength": 1},
  "/page": {"minimum": 1}
}
```

### judge_05-audit_claims

완료 보고 직전 또는 여러 지시를 받았을 때 현재 프로젝트 `.rhinobeyond/scene.sqlite3`의 Plan 기록(`output_refs` 실존·`.3dm` 혼입·`takeaways` 성격)을 읽기 전용으로 확인한다. 최종 PDF의 SHA-256 영수증과 미검수 페이지, intersect_01-find tool의 미판정 쌍(`unassessed_pairs`), 레이어 명명 규약(`M::*`, `D::*`, `ASSETS::ASSETS`), 플롯박스 초과 치수를 대조한다. 후보 항목·보고문·조회한 회차에서 질문이 생기면 지시 맥락, 후보 항목, 보고문, 로컬 대조 결과와 해당 Plan 요약을 OpenGateway의 `sionic-ai/decider-4b`에 보내 적용 범위와 과장 보고 여부를 점검한다. Plan에 지정한 회차나 활성 회차가 없으면 `plan_version_not_found`와 회차 번호를 알리고 그 회차의 질문과 요약을 제외한다. 남은 질문이 없으면 전송 없이 `local_only`로 반환한다.

```ts
type JudgeClaimsResult =
  | {
      mode: "local_only" | "live";
      deterministic_facts: Record<string, unknown>;
      plan_record?: Record<string, unknown> | null;
      model_answers?: Record<string, unknown>;
      review_queue: Array<Record<string, unknown>>;
      usage?: JudgeAggregateUsage;
    }
  | JudgeError;

declare const tools: {
  mcp__rhino__judge_05_audit_claims(args: {
    connection_id: string;
    // 현재 프로젝트 .rhinobeyond/scene.sqlite3에서 읽기 전용으로 검증할 Plan ID.
    plan_id?: string | null;
    // 검증할 Plan 회차 번호. 생략하면 활성 회차를 조회한다. 실제로 읽은 회차만 plan_record.inspected_version_no에 표시한다.
    version_no?: Integer | null;
    // 제출 PDF의 프로젝트 상대 경로.
    pdf_path?: string | null;
    // 실제로 확대 확인을 완료한 1-based 페이지 목록.
    inspected_pages?: Integer[] | null;
    // SHA-256 검수 영수증 JSON의 프로젝트 상대 경로.
    receipt_path?: string | null;
    // intersect_01-find tool 결과 요약(intersections, unassessed_pairs, assessment 등).
    intersect_summary?: Record<string, unknown> | null;
    // 명명 규약(M::*, D::*, ASSETS::ASSETS) 준수 여부를 확인할 레이어 이름 목록.
    layer_names?: string[] | null;
    // 도면 대 플롯박스 치수(drawing_width_m, drawing_height_m, plotbox_width_m, plotbox_height_m).
    plotbox_check?: Record<string, number> | null;
    // 사용자 지시 원문 및 맥락 텍스트. · 기본값 ""
    instructions_context?: string;
    // 지시 범위(수정·삭제·보존·참고용·보류)를 분류할 항목 사전(키: 항목 설명).
    candidate_items?: Record<string, string> | null;
    // 과장 보고 여부를 대조할 완료 보고 초안 텍스트. · 기본값 ""
    agent_report?: string;
  }): Promise<CallToolResult<JudgeClaimsResult>>;
};
```
