## connect

### connect_01-list_up

열린 Rhino 문서와 연결 상태를 조회한다. available이면 host_id와 model_path로 connect_02-session tool에 연결을 요청한다. ready이면 connection_id로 바로 작업한다.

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
    }>;
  }>>;
};
```

### connect_02-session

connect_01-list_up tool에서 고른 문서의 host_id와 model_path로 연결한다. 같은 문서에 이미 연결되어 있으면 기존 connection_id를 반환한다.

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
  }): Promise<CallToolResult<ConnectedSession>>;
};
```

### connect_03-start_session

저장된 .3dm을 새 Rhino 창에서 연다. 시작을 기다리는 중이면 같은 경로와 request_id로 조회한다. 독립 실행이 거부되면 Rhino에서 파일을 열고 almondconnect를 실행한다.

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
