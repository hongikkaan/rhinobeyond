## script

### script_01-run_project_python

선택한 Plan·Loop 폴더에서 Python을 실행한다. 상대 경로로 산출물을 쓰고 JSON 결과는 result에 할당한다.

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

RhinoCode에서 스크립트나 명령을 실행한다. 완료가 불확실하면 request_id로 실행 기록과 모델 상태를 확인한다.

```ts
declare const tools: {
  mcp__rhino__script_02_run_rhino(args: {
    connection_id: string;
    // Python은 result에 JSON 호환 값, C# 문장 본문은 result_json에 JSON을 할당. doc은 연결 문서. 명령 매크로는 !·Pause·대화상자 없이 종료해야 한다.
    script: string;
    // 기본값 "python" (Python 3)
    language?: "python" | "python2" | "csharp" | "csharp-script" | "command";
    // 1~600초, 기본 60. 60초 이내에 완료를 확인하지 못하면 pending과 request_id를 반환할 수 있다.
    timeout_seconds?: Integer;
  }): Promise<JsonResult<ExecutionReceipt>>;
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

사용자가 영구 저장을 요청하면 연결 문서 전체를 기존 .3dm 경로에 저장한다.

```ts
declare const tools: {
  mcp__rhino__script_04_save_document(args: {
    connection_id: string;
  }): Promise<JsonResult<{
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
