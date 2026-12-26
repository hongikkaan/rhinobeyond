# Script Presets (`script_preset`)

`script_preset`은 반복되는 Rhino 작업을 안전하게 재사용할 수 있도록 작업 유형별 폴더(`drawing/`, `clipping/` 등)에 모아 둔 검증된 RhinoCode 스크립트 모음이다. `.cs` 프리셋은 `script_02-run_rhino` tool에 `script_path="preset:<분류>/<파일>.cs"`, `language="csharp"`, `preset_params={...}`를 전달해 실행하고, `.py` 프리셋은 `script_path="preset:<분류>/<파일>.py"`, `language="python"`, `preset_params={...}`로 실행한다. `script_02-run_rhino` tool이 `preset_params`를 파일 내부 자리표시자(`PRESET_PARAMS_JSON`)에 자동 주입하므로 코드를 매번 손으로 다시 작성하지 않고 바로 호출할 수 있다. (내장 C# 프리셋은 RhinoCode 래퍼의 `Action` 본문으로 실행되므로 별도 `using` 선언이나 `BeginUndoRecord`가 필요 없으며, `result_json`이 결과 객체로 반환된다.)

---

## `drawing/` — 도면·단면 스타일·주석·레이어

### `preset:drawing/set_layer_section_style.cs`
- **언어**: `csharp`
- **목적**: 재질/원본 레이어(`M::...` 등)에 Rhino 8 `SectionStyle` 해치 패턴·축척·회전·배경 채움·경계선 폭 배율을 안전하게 설정하고 검증 결과를 반환한다. 단면 해치가 비어 있을 때 2D 커스텀 해치를 직접 그리지 말고, 이 프리셋으로 원본 레이어 `SectionStyle`을 먼저 설정한 뒤 `drawing_06-generate_plan_section` tool을 재실행한다.
- **자동 해치 로드 지원**:
  1. Rhino 8 내장 기본 해치: `Solid`, `Hatch1`, `Hatch2`, `Hatch3`, `Dash`, `Grid`, `Grid60`, `Plus`, `Squares` (문서에 없으면 자동 등록).
  2. 사용자가 설치한 로컬 `.pat` 파일은 `src/mcp/drawing/patterns/`에서 찾는다. `preset_params.default_pat_dir`에 다른 폴더를 지정할 수 있다. 저장소와 Python 패키지에는 이 파일들이 포함되지 않는다.
- **`preset_params` 입력 규격**:

| 키 | 타입 | 필수 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| `layer_path` | `string` | 예 | — | 대상 로컬 레이어 전체 경로 (예: `"M::mineral::concrete-smooth"`). Worksession 참조 레이어는 거부됨. |
| `hatch_pattern` | `string` | 아니오 | `"Solid"` | 해치 패턴 이름 (`"None"`이면 해치 제거 `-1`; 문서→Rhino 내장→로컬 `.pat` 순 자동 탐색·등록). |
| `hatch_scale` | `number` | 아니오 | `1.0` | 양수 해치 축척 배율. |
| `hatch_rotation_deg` | `number` | 아니오 | `0.0` | 해치 회전 각도(도, 내부에서 라디안 변환). |
| `boundary_width_scale` | `number` | 아니오 | 유지 | 선택적 단면 경계선 폭 배율(양수). |
| `background_fill` | `string` | 아니오 | 유지 | `"None"` \| `"SolidColor"` \| `"Viewport"`. |

- **반환(`result`)**: `{ layer_path, hatch_index, hatch_pattern, hatch_source, hatch_scale, hatch_rotation_deg, boundary_width_scale, background_fill }`

### `preset:drawing/add_page_annotations.cs`
- **언어**: `csharp`
- **목적**: 지정한 Layout(`RhinoPageView`)의 PageSpace(mm 단위)에 텍스트(`text`), 지시선(`leader`), 축척바(`scale_bar`) 주석을 일괄 생성하고 생성된 GUID 목록을 반환한다.
- **`preset_params` 입력 규격**:

| 키 | 타입 | 필수 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| `layout_name` / `layout_id` | `string` | 둘 중 하나 | — | 대상 Layout 이름 또는 MainViewport GUID. |
| `layer_path` | `string` | 아니오 | `"D::Text"` | 주석 저장 레이어(없으면 자동 생성). |
| `items` | `object[]` | 예 | — | `{ type: "text"|"leader"|"scale_bar", position_mm?, points_mm?, text?, label?, height_mm?, length_mm?, bar_height_mm?, segments?, name? }` 배열. |

- **반환(`result`)**: `{ layout_name, layout_id, layer_path, created_count, created_ids }`

### `preset:drawing/set_layer_state.cs`
- **언어**: `csharp`
- **목적**: 지정한 로컬 레이어(선택적으로 하위 레이어 포함)의 가시성(`visible`)·잠금(`locked`) 상태를 일괄 전환하고 적용 상태를 재검증한다(Worksession 참조 레이어 거부).
- **`preset_params` 입력 규격**:

| 키 | 타입 | 필수 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| `layers` | `object[]` | 예 | — | `{ layer_path, visible?, locked?, include_children? }` 배열. |

- **반환(`result`)**: `{ updated_layers, layers: [{ layer_path, visible, locked, modified }] }`

---

## `clipping/` — 클리핑 평면

### `preset:clipping/create_clipping_plane.cs`
- **언어**: `csharp`
- **목적**: 지정한 원점·축·크기·레이어에 `ClippingPlaneObject`를 생성한다(`List<Guid>` 오버로드 고정으로 IronPython/Python.NET 타입 변환 오류 방지).
- **`preset_params` 입력 규격**:

| 키 | 타입 | 필수 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| `name` | `string` | 예 | — | 클리핑 평면 객체 이름. |
| `origin` | `[x, y, z]` | 예 | — | 평면 원점 좌표(모델 단위 mm). |
| `xaxis` | `[x, y, z]` | 예 | — | 평면 X축 방향 벡터(자동 정규화). |
| `yaxis` | `[x, y, z]` | 예 | — | 평면 Y축 방향 벡터(자동 정규화). |
| `width_mm` | `number` | 아니오 | `5000.0` | 평면 표시 폭(양수). |
| `height_mm` | `number` | 아니오 | `5000.0` | 평면 표시 높이(양수). |
| `layer_path` | `string` | 아니오 | `"D::Clipping"` | 저장 레이어 전체 경로(없으면 자동 생성). |
| `viewport_ids` | `string[]` | 아니오 | 활성 뷰포트 | 클리핑을 적용할 뷰포트 GUID 목록. |

- **반환(`result`)**: `{ clipping_plane_id, name, layer_path, origin, normal, viewport_ids }`

---

## `modeling/` — 평면·구획 스터디 및 2D↔3D 교체(Upsert) 생성

### `preset:modeling/bake_elements.cs`
- **언어**: `csharp`
- **목적**: 객체별 고유 논리 ID(`id`)가 부여된 벽(`wall`)·슬래브(`slab`)·기둥(`column`) 목록(인라인 `elements` 배열 또는 한 줄당 객체 1개인 `jsonl_path`)을 받아 **`mode: "2d"`(평면 복선·창호·문 스윙 커브)** 또는 **`mode: "3d"`(개구부가 차집합된 닫힌 Brep 솔리드)**로 생성한다. 생성된 Rhino 객체의 `UserText`(`rb:batch_id`, `rb:elem_id`, `rb:bake_mode`)로 대상을 추적하므로, 치수를 수정해 재실행하거나 `"2d"` 스터디 후 `"3d"`로 다시 bake하면 **기존에 구워진 2D/3D 객체를 자동으로 삭제하고 새 형상으로 깔끔하게 교체**한다(별도 GUID 역기입 불필요, 선택형 편의 프리셋).
- **`preset_params` 입력 규격**:

| 키 | 타입 | 필수 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| `mode` | `"2d"` \| `"3d"` | 아니오 | `"2d"` | `"2d"`는 평면 구획 커브, `"3d"`는 솔리드 Brep 생성(동일 `batch_id`/`id`의 이전 2D·3D 객체를 자동 교체). |
| `batch_id` | `string` | 아니오 | `"default"` | 스터디·층·대안 묶음 식별자(예: `"1F_plan_A"`). 교체·정리 범위를 격리한다. |
| `elements` | `object[]` | 둘 중 하나 | — | 인라인 요소 배열. 각 항목은 고유 `id`(`"W-01"` 등)와 `kind`(`"wall"`\|`"slab"`\|`"column"`) 포함. |
| `jsonl_path` | `string` | 둘 중 하나 | — | 한 줄당 요소 JSON 1개를 담은 `.jsonl` 경로(프로젝트 상대경로 또는 절대경로, `#`/`//` 주석 허용). |
| `layer_path` | `string` | 아니오 | `"D::Study2D"` / `"D::Study3D"` | 기본 저장 레이어(`D::*` 또는 `M::<category>::<material_id>`; 요소별 `layer_path` 지정 가능). |
| `prune_missing` | `boolean` | 아니오 | `true` | `true`이면 같은 `batch_id` 내 기존 객체 중 이번 입력에서 빠진 `id`도 함께 삭제. |
| `clear_batch` | `boolean` | 아니오 | `false` | `true`이고 요소가 비어 있으면 해당 `batch_id`의 기존 bake 객체를 일괄 삭제. |
| `cut_offset_mm` | `number` | 아니오 | `1200.0` | `mode="2d"`에서 벽 절단선 기준 높이(`z0` 기준 상대 mm). |

- **요소별 필드 요약**:
  - `wall`: `{ id, kind: "wall", a: [x1,y1], b: [x2,y2], thickness(또는 t): 200, z0: 0, height(또는 h): 3000, openings?: [{ offset(또는 center_offset), width(또는 w), kind?: "door"|"window"|"opening", sill?: 0|900, head?: 2100, swing?: "left"|"right"|"none" }] }`
  - `slab`: `{ id, kind: "slab", points(또는 boundary): [[x,y], ...] (또는 min:[x0,y0], max:[x1,y1]), z0: 0, thickness(또는 t): 200, voids?: [[[vx,vy], ...]] }`
  - `column`: `{ id, kind: "column", center: [cx,cy], width(또는 w): 400, depth(또는 d): 400 (또는 원형 radius/r), rotation_deg?: 0, z0: 0, height(또는 h): 3000 }`
- **반환(`result`)**: `{ batch_id, mode, default_layer_path, deleted_prev_count, baked_element_count, created_object_count, elements: [{ id, kind, object_ids }] }`
