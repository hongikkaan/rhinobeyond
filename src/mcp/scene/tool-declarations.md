## scene

Holon 등록과 Scene 연결은 별개다. Scene 연결이 0개여도 Holon 등록, 식별자, Rhino 그룹과 구성원, 계층 및 저장된 의미 정보는 그대로 보존한다. 연결 해제는 해당 Scene과의 관계만 삭제한다. Holon의 의미는 `meaning`으로 등록하고 수정한다. 여러 Scene에 연결된 Holon을 수정하면 각 Scene 조회에 같은 최신 값이 표시된다.

### scene_01-add_objects

Rhino 객체를 Scene에 추가하거나 해당 Scene에서 제외한 Holon 구성원을 복원
응답의 인덱스는 object_ids에서 0부터 센다.

```ts
type SceneFieldGroup = "scope" | "state" | "geometry" | "audit" | "all";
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
    // 일반 형상·클리핑 평면의 Rhino 객체 GUID, 최대 4096개.
    object_ids: string[];
    // scene_07-list tool에서 조회한 Scene ID
    scene_id: string;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<JsonResult<{
    // Holon을 통해 이미 포함된 객체도 해당
    already_present_indices?: Integer[];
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
  }): Promise<JsonResult<{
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
  }): Promise<JsonResult<{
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
  }): Promise<JsonResult<{
    error_code?: string;
    message?: string;
    scene?: Omit<SceneRecord, "scene_id" | "created_at"> & {
      direct_holons?: SceneHolonSummary[];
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
  }): Promise<JsonResult<{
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
  }): Promise<JsonResult<ScenePage & {
    error_code?: string;
    message?: string;
    model_path?: string;
    objects?: SceneMember[];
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
  }): Promise<JsonResult<ScenePage & {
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
  }): Promise<JsonResult<{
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
  }): Promise<JsonResult<{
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

객체를 Scene에서 제외. Rhino 형상과 Holon 그룹은 보존.
응답의 인덱스는 object_ids에서 0부터 센다.

```ts
declare const tools: {
  mcp__rhino__scene_10_remove_objects(args: {
    connection_id: string;
    // 일반 형상·클리핑 평면의 Rhino 객체 GUID, 최대 4096개.
    object_ids: string[];
    // scene_07-list tool에서 조회한 Scene ID
    scene_id: string;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
  }): Promise<JsonResult<{
    already_absent_indices?: Integer[];
    error_code?: string;
    failed_indices?: Integer[];
    message?: string;
    status?: string;
  }>>;
};
```

### scene_11-sync_holon

현재 Rhino 구성원으로 Holon 등록 정보를 갱신한다. holon_ids 또는 scene_id로 대상을 선택한다. 둘 다 생략하면 연결 모델 전체를 확인한다. holon_ids는 서로 다른 ID 1~64개다. 한 Holon의 그룹 일치를 확인하려면 holon_id와 rhino_group_id를 함께 보낸다. Scene 범위에 부모 Holon이 빠져 있으면 응답의 next_action을 따른다.

```ts
declare const tools: {
  mcp__rhino__scene_11_sync_holon(args: {
    connection_id: string;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
  } & (
    | { holon_ids: string[]; holon_id?: never; scene_id?: never; rhino_group_id?: never }
    | { holon_id: string; rhino_group_id?: string; holon_ids?: never; scene_id?: never }
    | { scene_id?: string; holon_ids?: never; holon_id?: never; rhino_group_id?: never }
  )): Promise<JsonResult<{
    // 등록 내용이 바뀐 항목만 계산하며 변경이 없으면 리비전 유지
    changed?: Integer;
    checked?: Integer;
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
    scene_revisions?: Record<string, Integer>;
    status?: string;
    // present 이외 상태의 등록 수
    unavailable?: Integer;
  }>>;
};
```

### scene_12-update

Scene의 이름, 설명, 프로젝트 파일 연결 수정. 생략하거나 null인 항목은 기존 값을 유지한다.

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
  }): Promise<JsonResult<{
    error_code?: string;
    message?: string;
    scene?: { scene_id?: string; revision: Integer };  // 저장된 값이 바뀌면 증가
    status?: string;
  }>>;
};
```

### scene_13-upsert_holon

건축 요소의 묶음을 Holon으로 등록하거나 갱신한다. 기존 Rhino 그룹의 이름은 Rhino에서 읽는다. 새 Holon은 Scene 연결 없이 등록하며, 기존 Holon을 갱신해도 Scene 연결은 유지된다. Scene 연결은 scene_14-change_holon_membership tool에서 변경한다. 등록 변경 여부가 불확실하면 scene_11-sync_holon tool로 확인한다.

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
  }): Promise<JsonResult<{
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
  }): Promise<JsonResult<{
    changed?: boolean;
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
