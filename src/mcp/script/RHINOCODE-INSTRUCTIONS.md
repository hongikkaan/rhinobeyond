# RhinoCode 실행 및 스크립팅 지침

`script_02-run_rhino` tool은 연결된 Rhino의 ScriptEditor(`StartScriptServer` 활성 상태)에서 코드나 커맨드를 실행합니다. 먼저 `context_04-get_project_info` tool(`option=["runtime"]`)의 `runtime.rhinocode`로 활성 여부를 확인하세요.

반복 작업(단면 스타일·레이어 상태·페이지 주석·클리핑 평면 등)은 직접 스크립트를 작성하기 전에 `context_01-get_policy tool(policy="script_preset")`로 내장 프리셋(`preset:...`)을 먼저 확인하세요. 객체 메타데이터 키·레이어 규칙은 `context_01-get_policy tool(policy="metadata")`로 조회합니다.

---

## 1. 실행 계약 (`script_02-run_rhino` · `script_01-run_project_python`)

- **`language` 선택**: `python`(기본값, CPython 3), `python2`(IronPython 2.7), `csharp` / `csharp-script`(ScriptEditor C# statement body), `command`(Rhino 커맨드 문자열). VBScript(`.rvb`/`.vbs`)는 지원하지 않습니다.
- **실행 환경 (`doc`, 결과 변수, 경로)**:
  - `doc`은 연결된 활성 `Rhino.RhinoDoc`이며 `scriptcontext.doc`도 같은 문서입니다.
  - **Python**: `result = {...}`에 JSON 직렬화 가능한 값을 할당합니다.
  - **C# (`csharp` / `csharp-script`)**: 래퍼 `Action` 본문으로 실행되는 **statement body**만 작성하고 JSON 문자열 `result_json = "...";`에 결과를 넣습니다. 구형 `class Script { public static ... Run(RhinoDoc doc) }` 형식은 쓰지 마세요.
  - `project_root`는 프로젝트 루트 절대경로, `artifact_dir`는 `plan_03-set_working` tool이 선택한 현재 회차 `<NN>`의 프로젝트 상대경로입니다. 산출물 파일은 `os.path.join(project_root, artifact_dir, "out.json")`처럼 기록합니다.
  - cwd는 `script_01-run_project_python` tool이 `<NN>` 폴더, `script_02-run_rhino` tool이 프로젝트 루트입니다. `RHINOBEYOND_PROJECT_ROOT`, `RHINOBEYOND_MODEL_PATH`, `RHINOBEYOND_ARTIFACT_DIR`은 실행 중에만 바인딩됩니다.
- **외부 venv와 런타임 격리**: 외부 MCP 워커의 가상환경 패키지가 Rhino Python에도 있다고 가정하거나 자동 설치하지 마세요. PID·포트·pipeId·토큰은 런타임이 관리하므로 다른 Rhino 프로세스/문서 식별자를 소스에 복사하지 마세요.
- **Undo·Redraw 관리**: 래퍼가 `finally`에서 Undo record, `doc.Views.RedrawEnabled`, `scriptcontext.doc`, cwd, 환경 변수를 자동 관리·복구합니다. 사용자 코드에서 수동 Undo record를 열거나 닫지 마세요.
- **스레드·대화형 입력 금지**: 모든 변경은 Rhino UI 스레드에서 동기 실행됩니다. 백그라운드 스레드 문서 수정, `Pause`, 뷰포트 선택 대기, 다이얼로그 호출 대신 **명시적 객체 GUID**를 사용하세요.
- **응답 확인과 복구**: `executed`는 본문 실행 완료를 뜻합니다. 저장이 필요하면 `script_04-save_document` tool을 호출하세요. 타임아웃·취소 후에는 `request_id`로 `script_03-get_execution` tool을 조회해 문서 상태를 확인하며, 미확정 변경을 자동 재시도하지 마세요.

---

## 2. `language="command"` 매크로 및 명령행 복구

| 토큰 / 규칙 | 의미 및 헤드리스 제약 |
| --- | --- |
| `_Command` | 영문 불변(locale-independent) 커맨드 이름 (예: `_SelAll`, `_Delete`) |
| `-Command` | 다이얼로그 없이 명령행 입력만 받는 스크립트 모드 (예: `_-ImportLayout`, `_-Properties`) |
| `_Enter` / `_EnterEnd` | 현재 또는 다단계 프롬프트 완료 |
| `"..."` | 공백 포함 경로·레이어·블록 이름 인용 |

- **금지 사항**: 매크로나 `rs.Command(...)`에 `!` 접두어나 `Pause`를 넣지 마세요. 한 번에 한 커맨드만 실행하고 `-` 모드에서 모든 프롬프트를 완결합니다.
- **Worksession**: 옵션 확인을 위해 `_-Worksession _Current`를 실행하지 마세요. 현재 모델과 첨부 파일은 `context_04-get_project_info` tool(`option=["project"]`)로 확인합니다. 문서를 교체하는 명령을 Python·C#에서 감싸 실행하지 마세요.
- **복구**: `recovering`이면 기존 연결과 실행 ID로 `script_03-get_execution` tool을 조회합니다. 원래 명령이나 `_Cancel`을 추가로 보내지 마세요. `ready`에서 비모달 명령줄 대기가 확인된 경우에만 `script_02-run_rhino` tool(`language="command", script="_Cancel"`)을 한 번 사용합니다. 모달 창은 중단하고 사용자에게 알립니다.
- **`script_path` 인코딩·파일명**: `utf-8-sig`(Windows는 `cp949`, `mbcs` fallback)로 읽습니다. `python2`에서는 stdlib와 겹치는 파일명(`random.py`, `os.py`) 및 비ASCII 문자를 피하세요.

---

## 3. RhinoCommon 네임스페이스 및 핵심 패턴

Python에서는 `import Rhino`, `import scriptcontext as sc`로 RhinoCommon 전체를 사용합니다.

| 용도 | 네임스페이스 | 핵심 타입 |
| --- | --- | --- |
| 문서·단위·공차·수학 | `Rhino` | `RhinoDoc`, `RhinoApp`, `RhinoMath` (`Rhino.DocObjects.RhinoMath` 아님) |
| 객체·속성·레이어 | `Rhino.DocObjects` | `RhinoObject`, `ObjectAttributes`, `Layer`, `ObjectType` |
| 문서 테이블 | `Rhino.DocObjects.Tables` | `LayerTable`, `InstanceDefinitionTable`, `MaterialTable` |
| 파일 I/O | `Rhino.FileIO` | `File3dm`, `File3dmObject` |
| 기하·교차 | `Rhino.Geometry`, `...Intersect` | `Point3d`, `Vector3d`, `Transform`, `Plane`, `BoundingBox`, `Curve`, `Brep`, `Extrusion`, `Mesh`, `SubD`, `Intersection` |
| 뷰·디스플레이·재질 | `Rhino.Display`, `Rhino.Render` | `RhinoView`, `RhinoViewport`, `RhinoPageView`, `DisplayPipeline`, `RenderMaterial` |

### Python 3 / C# statement body 공통 규칙

- **공차·GUID**: `tol = doc.ModelAbsoluteTolerance`를 사용합니다. GUID→객체는 `doc.Objects.FindId(guid)`(또는 `Find(guid)`)를 쓰고, CPython 3에서 `Guid.Empty` 판별은 `str(obj_id) == "00000000-0000-0000-0000-000000000000"`이 안전합니다.
- **C# 기본 `using`**: 래퍼가 `System`, `System.IO`, `System.Text`, `System.Collections.Generic`, `Newtonsoft.Json`, `Newtonsoft.Json.Linq`, `Rhino`만 import하므로 `Rhino.Geometry.*`, `Rhino.DocObjects.*`, `System.Linq.*` 등은 정규화 이름을 쓰세요. 오버로드 모호성이 있으면 `new List<System.Guid> { ... }`처럼 명시합니다.
- **반복·헤드리스 체크**: 긴 루프는 `Rhino.RhinoApp.EscapeKeyPressed`를 폴링하고, 헤드리스 확인은 `getattr(Rhino.RhinoApp, "IsHeadless", None)`을 우선 사용합니다.
- **Boolean·솔리드 위생**: `CreateBooleanUnion` 등 결과의 `None`/빈 배열, `IsValid`, `IsSolid`, 체적 변화를 확인한 뒤 원본을 교체·삭제하세요. 닫힘 여부만으로 중첩 제거를 단정하지 말고 `MergeCoplanarFaces(tol)`로 공면 분할선을 정리합니다.
- **슬래브·벽체 위 마감 면 생성**: 구조 Brep을 훼손하지 않으려면 대상 `BrepFace`를 `face.DuplicateFace(False)`로 복제한 뒤 `Brep.CreateFromOffsetFace(face, distance, tol, False, True)` 또는 압출로 생성해 `doc.Objects.AddBrep(...)`에 추가하고, 전용 재질·메타데이터 도구로 `M::<category>::<material_id>`를 부여하세요.

```python
import Rhino, scriptcontext as sc
doc = sc.doc
tol = doc.ModelAbsoluteTolerance
attrs = Rhino.DocObjects.ObjectAttributes()
idx = doc.Layers.FindByFullPath("D::Draft", -1)
if idx >= 0:
    attrs.LayerIndex = idx
attrs.Name = "SectionGuide"
pt_id = doc.Objects.AddPoint(Rhino.Geometry.Point3d(0.0, 0.0, 0.0), attrs)
```

---

## 4. `rhinoscriptsyntax` 헤드리스 치트시트

`import rhinoscriptsyntax as rs`는 단건/소규모 편집에 쓰고 대량 루프는 RhinoCommon을 우선하세요.

- **기하**: `rs.AddPoint`, `AddLine`, `AddPolyline`, `AddCircle`, `AddArc`, `AddCurve`, `AddInterpCurve`, `AddBox`, `AddPlanarSrf`, `AddLoftSrf`, `AddExtrusion`, `ExtrudeCurveStraight`
- **객체·변환**: `rs.ObjectLayer`, `ObjectName`, `ObjectType`, `IsCurve/IsSurface/IsBrep/IsMesh/IsPoint`, `DeleteObject/DeleteObjects`, `CopyObject`, `MoveObject`, `RotateObject`, `ScaleObject` (재질·표시 색상은 `rs.ObjectColor` 대신 전용 재질 도구 권장)
- **커브**: `rs.CurveLength`, `CurveDomain`, `EvaluateCurve`, `CurveStartPoint/CurveEndPoint`, `CurveClosestPoint`, `DivideCurve`, `IsCurveClosed/IsCurvePlanar`
- **레이어·문서·뷰**: `rs.AddLayer`, `CurrentLayer`, `LayerNames`, `LayerVisible`, `ObjectsByLayer`, `UnitAbsoluteTolerance`, `UnitSystem`, `ViewNames`, `CurrentView`, `ZoomExtents`
- **커맨드**: `rs.Command("_-Circle 0,0,0 5 _Enter", echo=False)` (`!`·`Pause` 금지)

---

## 5. 내부 도구와 공개 스크립트 경계

재질·레이어 설정, 자산 배치·교환, 캡처, `PlanSection`의 내부 C# 구현은 자체 Bridge 계약을 사용합니다. 공개 스크립트 실행에서 내부 전용 경로로 우회하거나 내부 상태 파일을 직접 수정하지 마세요.

*Reference sections condensed from `awesome-copilot/skills/rhino3d-scripts` (MIT License, Copyright GitHub, Inc.).*
