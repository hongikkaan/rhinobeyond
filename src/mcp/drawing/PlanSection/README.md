# PlanSection

Rhino 명령행의 [수동 실행과 작업 선택](SPEC.md#1-실행과-출력-모드)에서 clipping을 선택하고 Create, Update, Move 또는 PDF를 실행한다. 독립 PowerShell 명령은 [PDF 사용법](SPEC.md#10-3dmpdf-출력과-독립-pdf-실행)을 따른다.

## MCP에서 사용

연결한 문서에서 `drawing_06-generate_plan_section` tool에 관측한 clipping GUID를 전달한다. 아래 예시 GUID와 좌표를 현재 모델 값으로 바꾼다.

```json
{
  "operation": "Create",
  "clipping_ids": ["00000000-0000-0000-0000-000000000001"],
  "points": {"00000000-0000-0000-0000-000000000001": [10000, 0, 0]},
  "hatch": true,
  "small_details": false,
  "include_attachments": true
}
```

좌표는 문서 단위의 새 절대 원점이다. Update에는 `points`를 생략하고, Move에는 모든 clipping의 새 원점을 지정한다. Worksession 형상과 clipping의 선택은 [입력 범위](SPEC.md#3-clipping과-모델-입력의-범위)를 따른다.

## 기존 명령과 검사

기존 Rhino 별칭과 PowerShell 명령이 가리키는 [PlanSection.py](../../features/modeling/PlanSection/PlanSection.py)와 [PlanSectionPDF.ps1](../../features/modeling/PlanSection/PlanSectionPDF.ps1)은 이 폴더의 원본을 실행한다. PDF 명령에는 같은 인자와 종료 코드가 전달된다.

원본 GUID, 배치, 빈 결과와 오류 복구는 [PlanSection 명세](SPEC.md)에 정리되어 있다. 리포 루트에서 `./src/bridge/run_tests.ps1 -Development`로 오프라인 검사를 실행한다. 실제 RhinoCore·PDF 검사 절차는 [검사 안내](SPEC.md#11-mcp-없는-테스트)를 따른다.
