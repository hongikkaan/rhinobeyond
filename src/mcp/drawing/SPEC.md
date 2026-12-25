# 도면

[공개 도구](../../../TOOL-DECLARATIONS-CURRENT.md#drawing)는 레시피 목록·상세, 레이어 스타일 적용, 해치 패턴 가져오기와 PlanSection을 제공한다. 사용자 라이브러리의 위치와 기존 시트 기록을 보존한다.

## 도면 스타일

`DrawingStyleManager`는 스타일 적용 한 번에 선종류 이름별로 문서를 한 번 조회한다. 앞뒤 공백과 대소문자만 다른 이름은 같은 선종으로 처리한다. Rhino가 없는 이름에 대해 Continuous를 반환할 수 있으므로 반환된 이름까지 대조한다.
같은 선종을 요청한 레이어는 기존 인덱스나 이번 적용에서 만든 인덱스를 공유한다. 표준 D 선종이 매니페스트와 다르면 `overwrite=true`로만 교체할 수 있으며, 생성된 `D::PlanSection` 도면에서 사용하는 선종은 보호한다.
Python MCP는 패키지의 `drawing/linetype/manifest.json` 경로를 native 요청에 전달한다. 새 선종을 만들거나 표준 D 선종의 패턴을 대조할 때 이 파일을 읽는다. Continuous에는 별도 정의가 필요 없다. 각 세그먼트에는 유한한 양수 길이와 명시적인 실선/공백 여부가 필요하다. 필요한 파일을 읽을 수 없거나 정의가 누락 또는 유효하지 않으면 Undo 시작 전에 오류를 반환한다.

[수동 작도 표준 D](standard_d.json)는 선택한 서브레이어와 필요한 상위 레이어를 함께 준비한다. [사용자 레시피](../../../asset/drawing/DrawingRecipes/README.md)가 표준 D를 포함할 때 기존 수동 레이어의 변경은 명시적 덮어쓰기 선택을 따른다. 생성된 단면의 레이어는 별도로 관리한다.

## 해치

자산 색인에서 확인한 `.pat` 파일을 연결된 문서로 가져온다. [가져오기 구현](native/DrawingHatches.cs)은 설정한 도면 라이브러리 안에 있는 파일을 읽고 문서에 없는 이름만 추가한다. 같은 이름의 기존 패턴은 재사용한다.

## PlanSection

[사용 절차](PlanSection/README.md)와 [형상·배치·Undo·PDF 명세](PlanSection/SPEC.md)를 따른다.
