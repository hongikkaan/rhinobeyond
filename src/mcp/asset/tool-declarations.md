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
