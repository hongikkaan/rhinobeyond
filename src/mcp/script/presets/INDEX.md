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
