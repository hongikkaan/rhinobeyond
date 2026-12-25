## capture

### capture_02-inspection

작업 화면을 유지하며 여러 시점과 객체 범위를 타일 PNG로 비교한다. 범위는 문서의 표시 상태 기준이며 픽셀 가시성은 이미지에서 확인한다.

```ts
// inspect_03-get_document_context tool의 display_modes[].id
type DisplayModeId = string;
// path는 프로젝트 상대 경로. connection 파일은 연결 해제 때 정리된다.
type CaptureFile = { status?: "saved" | "error"; path?: string; lifetime?: "plan" | "connection"; bytes?: Integer; sha256?: string; error_code?: string; message?: string };

declare const tools: {
  mcp__rhino__capture_02_inspection(args: {
    connection_id: string;
    // 타일 1..16개. 타일별 범위가 비어 있으면 공통 범위 또는 문서 표시 상태를 사용.
    views: Array<{
      // 기본 current
      direction?: "current" | "top" | "bottom" | "front" | "back" | "left" | "right"
        | "iso_ne" | "iso_nw" | "iso_se" | "iso_sw" | "below_ne" | "below_nw" | "below_se" | "below_sw";
      display_mode?: DisplayModeId;
      // current에서 범위 객체에 맞게 확대. object_ids 필요.
      frame_objects?: boolean;
      label?: string; // 120자 이하
      object_ids?: string[]; // 최상위 객체 GUID 0..512개. 블록 인스턴스 포함.
    }>;
    // 1..뷰 개수. 생략 시 자동 격자.
    columns?: Integer | null;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
    // 타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 480
    height?: Integer;
    // 활성화 없이 사용할 모델 뷰포트 GUID. Layout·Detail에서도 지정 가능.
    model_view_id?: string;
    // 모든 타일의 최상위 객체 GUID 1..4096개. 블록 인스턴스 포함. 타일별 object_ids와 동시 지정 불가.
    object_ids?: string[] | null;
    // 타일당 128..2048픽셀. 결합 이미지 제한도 적용. · 기본값 640
    width?: Integer;
  }): Promise<CallToolResult<{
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
      status?: "success" | "error";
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
  "/height": {"minimum": 128, "maximum": 2048},
  "/object_ids": {"minItems": 1, "maxItems": 4096, "uniqueItems": true},
  "/width": {"minimum": 128, "maximum": 2048}
}
```

### capture_03-current_view

현재 모델 뷰를 PNG로 캡처한다. 대상을 지정하면 실제 선택과 카메라가 바뀌며 isolate와 display_mode도 작업 화면에 적용된다. 고정 크기는 width·height와 scale_percent=100을 함께 지정한다.

현재 화면만 캡처하며 객체의 저장 공간을 확인하지 않는다. 활성 Detail을 포함한 Layout 탭은 지원하지 않는다.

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

declare const tools: {
  mcp__rhino__capture_03_current_view(args: {
    connection_id: string;
    // 레이블 확장 깊이 1..8. · 기본값 1
    depth?: Integer;
    // 생략 시 현재 연결의 저장 문서 경로 사용. 지정 시 그 경로와 일치해야 한다.
    expected_model_path?: string;
    // 128..2048픽셀
    height?: Integer | null;
    // 이미지 크기와 픽셀 기준 토큰 추정치 포함.
    include_usage?: boolean;
    // target_ids가 필요하며 확대 전에 격리.
    isolate?: boolean;
    // 주변 객체에도 최대 200개 표시하므로 화면을 가릴 수 있다.
    labels?: boolean;
    // 1..100. · 기본값 75
    scale_percent?: Integer;
    // 선택·확대할 대상 ID를 하나 이상 지정. 생략 시 현재 구도로 캡처.
    target_ids?: string[] | null;
    // 기본 object. 다른 종류에는 target_ids 필요. block에는 배치 객체 ID 사용.
    target_kind?: "object" | "group" | "block" | "holon";
    display_mode?: DisplayModeId;
    // 128..2048픽셀
    width?: Integer | null;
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
    message?: string;
    // null이면 뷰 변경 적용을 확인하지 못한 상태.
    mutation_applied?: boolean | null;
    // true면 현재 Rhino 상태를 확인한 뒤 다음 작업을 결정.
    requires_reconciliation?: boolean;
    status?: string;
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
  "/height": {"minimum": 128, "maximum": 2048},
  "/scale_percent": {"minimum": 1, "maximum": 100},
  "/width": {"minimum": 128, "maximum": 2048}
}
```

### capture_04-defined_view

Named View는 저장된 카메라로 캡처한다. Layout은 용지와 Detail의 인쇄 설정을 사용하므로 픽셀 크기·표시 모드·Detail 레이블을 생략한다.

Layout은 현재 탭과 관계없이 명시한 시트를 캡처하며, 이미지가 개별 객체의 실제 저장 공간을 증명하지는 않는다.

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
    // Named View 전용 128..2048픽셀. width와 scale_percent=100을 함께 지정.
    height?: Integer | null;
    // 이미지 크기와 픽셀 기준 토큰 추정치 포함.
    include_usage?: boolean;
    // 최대 200개. 주변 레이블과 겹칠 수 있다.
    labels?: boolean;
    // 1..100 범위의 상한. 전달 용량에 맞춰 더 작아질 수 있다. · 기본값 75
    scale_percent?: Integer;
    // Named View 전용 128..2048픽셀
    width?: Integer | null;
  }): Promise<CallToolResult<{
    error_code?: string;
    image_file?: CaptureFile;
    message?: string;
    status?: string;
  }>>;
};
```

**입력 제약**

```json
{
  "/depth": {"minimum": 1, "maximum": 8},
  "/height": {"minimum": 128, "maximum": 2048},
  "/scale_percent": {"minimum": 1, "maximum": 100},
  "/width": {"minimum": 128, "maximum": 2048}
}
```

### capture_05-manipulate_view

활성 원근 모델 뷰를 회전하거나 확대한다. rotate에는 mode와 0이 아닌 yaw_deg 또는 pitch_deg를, zoom에는 양수 factor를 사용한다. 결과는 capture_03-current_view tool에 대상 없이 호출해 확인한다.

조작하는 것은 현재 뷰이며, 객체가 속한 ModelSpace 또는 Layout의 PageSpace는 바뀌지 않는다.

```ts
declare const tools: {
  mcp__rhino__capture_05_manipulate_view(args: ConditionalInput<{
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
  }>): Promise<CallToolResult<{
    status: "success" | "error";
    camera_location?: [number, number, number];
    camera_target?: [number, number, number];
    error_code?: string;
    mutation_applied?: boolean | null;
    requires_reconciliation?: boolean;
    viewport_id?: string;
  }>>;
};
```

**입력 제약**

```json
{
  "/factor": {"exclusiveMinimum": 0}
}
```
