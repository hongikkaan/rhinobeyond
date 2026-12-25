## analysis

### analysis_01-list_design_codes

구조 해석의 설계기준 프로필 조회. 프로필 ID는 해석·시각화의 design_code에 전달한다.

```ts
declare const tools: {
  mcp__rhino__analysis_01_list_design_codes(args: {
    connection_id: string;
    // 기본은 요약. 수치와 조합식은 `parameters`로 요청.
    field_groups?: ("parameters" | "source" | "audit" | "all")[] | null;
  }): Promise<JsonResult<{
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
  connections?: string;
  // 기본 en1990은 선택 프로필의 SLS·ULS 조합 적용. unfactored는 양쪽에 G + Q 사용.
  design_basis?: string;
  // analysis_01-list_design_codes tool의 프로필 ID. 기본 eurocode, off는 비계수 G + Q.
  design_code?: string;
  // 기본 auto는 native 프레임 해석 우선. 셸 검증 또는 셸 형상으로만 native 입력이 거절된 경우 Karamba 경로를 사용한다.
  // karamba는 api → template → rule_based 순. 실제 경로는 analysis_method와 warnings에서 확인.
  engine?: string;
  // 강재 중공 단면 제작 방식. 기본 cold_formed는 좌굴 곡선 c, hot_finished는 a(S460은 a0).
  fabrication?: string;
  // true는 완전 고정, false는 회전이 자유로운 핀 지점. · 기본값 true
  fixed_supports?: boolean;
  // 바닥 구성층·마감의 추가 고정하중. 기본값 0.
  floor_dead_kn_m2?: number;
  // native 바닥 구획의 용도별 활하중. 45° 양방향 분담, 장단변비가 2:1을 넘으면 일방향. 기본값 0.
  // 가구·재실자 하중이 중복되지 않게 asset_loads와 load_kn을 조정.
  floor_load_kn_m2?: number;
  // 전체 추가 하중. native는 자유 절점에 하향(-Z) 균등 분배. 기본 10, 바닥·자산 하중으로 충당 시 0.
  load_kn?: number;
  // "Steel", "S355", "Concrete", "Wood", "Aluminium". · 기본값 "Steel"
  material?: string;
  // 기본값 true
  self_weight?: boolean;
  // 여러 절점으로 분할한 부재의 처짐 검토용 전체 경간.
  span_m?: number | null;
  // 기본 auto는 초기 불완전성을 반영하고 alpha_cr < 10에서 2차 해석, ≤ 1이면 불안정.
  // off는 초기 불완전성을 생략하는 1차 해석.
  stability?: string;
  // 6.10 또는 6.10ab(부재별로 더 불리한 6.10a/b). 프로필 고정식이 우선하며 충돌 시 경고.
  uls_combination?: string | null;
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
    structure_type?: string;
  }): Promise<JsonResult<{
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
    color_by?: string;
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
    view?: string;
  }): Promise<JsonResult<{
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
  }): Promise<JsonResult<{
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
    occupancy?: string;
    // 전체 구역 설치 기준. · 기본값 true
    sprinklered?: boolean;
    // 출구가 담당하는 층수. 기본 1. 2층 이상은 최소 2개 출구와 계단 폭 기준 적용.
    stories?: Integer;
    // 입력한 보행거리 중 최댓값을 검사하며, 빈 배열은 미검토다. · 기본값 []
    travel_distances_m?: Array<number>;
  }): Promise<JsonResult<{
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
    status?: "success" | "error";
    warnings?: string[];
    xy_tolerance_mm?: number;
    z_tolerance_mm?: number;
  }>>;
};
```
