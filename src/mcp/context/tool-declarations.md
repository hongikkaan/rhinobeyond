## context

### context_01-get_policy

Rhino 기술 자료를 조회한다. `basic`(기본값)은 공통 도구명과 자료 목록, `metadata`는 메타데이터 키·저장 위치·값 형식, `rhino_scripting`은 스크립팅 문서, `rhinocode`는 실행 지침이다.

```ts
type PolicyName = "basic" | "metadata" | "rhino_scripting" | "rhinocode";
type SourceRef = { path: string; sha256: string };
type PolicyContent =
  | { selected_policy: "basic"; available_policies: Record<PolicyName, string>; tools: string[] }
  | { selected_policy: "metadata"; policy: Record<string, unknown>; source_refs: SourceRef[] }
  | { selected_policy: "rhino_scripting"; scripting_skill: { sources: Array<SourceRef & { text: string }> } }
  | { selected_policy: "rhinocode"; text: string; source_refs: SourceRef[] };

declare const tools: {
  mcp__rhino__context_01_get_policy(args: {
    policy?: PolicyName;
  }): Promise<CallToolResult<{ guide_version: string } & PolicyContent>>;
};
```

### context_04-get_project_info

연결한 문서와 프로젝트를 조회한다. 조회 옵션(`option`)은 `project`, `document`, `layer_tree`, `named_views`, `layouts`, `current_plan_loop_step`, `runtime`까지 7개가 있다.

```ts
type ProjectOption = "project" | "document" | "layer_tree" | "named_views" | "layouts" | "current_plan_loop_step" | "runtime";
type ViewRef = { name: string; id?: string };

declare const tools: {
  mcp__rhino__context_04_get_project_info(args: {
    connection_id: string;
    // 세션 시작 시, `document`조회를 강력히 권한다.
    option?: ProjectOption[] | null;
    // Plan·Step ID, 문서 실행 번호와 RhinoCode pipe ID도 조회한다.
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
      // Phase·Scene에서 참조하는 프로젝트 등록 파일.
      files: Array<{ file_name: string; description: string | null }>;
      files_page: { total: Integer; offset: Integer };
      // 현재 Rhino에 첨부한 파일. []는 첨부 없음, null은 조회 실패.
      worksession_files: Array<{ file_path: string }> | null;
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
    // 현재 선택된 Plan·Loop·Step과 산출물 저장 경로를 함께 반환한다. Plan·Step ID는 include_ids=true일 때 제공한다.
    current_plan_loop_step?: {
      database: string;
      // 선택된 Plan이 없으면 null이다.
      plan: { name: string; id?: string; goal: string } | null;
      // 선택된 Step이 없으면 null이다. 저장된 목표가 없으면 goal은 빈 문자열이다.
      step: { name: string; id?: string; goal: string; takeaways: string; design_rationale: string } | null;
      loop_no?: Integer;
      read_only?: boolean;
      produced_location: {
        plan_artifact_dir: string | null;  // Plan 전체 폴더
        artifact_dir: string | null;       // 선택된 작업의 산출물 폴더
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

프로젝트에 파일명을 등록하거나 설명을 갱신한다. 기존 파일은 등록된 대소문자와 실제 저장된 설명을 돌려준다.

```ts
declare const tools: {
  mcp__rhino__context_05_upsert_project_file(args: {
    connection_id: string;
    file_name: string;  // 폴더를 제외한 파일명
    // 생략하거나 null이면 기존 설명을 유지하고, 빈 문자열이면 지운다.
    description?: string | null;
  }): Promise<CallToolResult<
    | { status: "success"; file_name: string; description: string | null }
    | { status: "error"; message: string }
  >>;
};
```
