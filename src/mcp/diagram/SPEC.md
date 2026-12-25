# 다이어그램 조회와 배치

[도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#diagram)에서 공개 입력과 응답을 관리한다. 목록·검색·상세는 다이어그램 라이브러리의 ID·등록 치수·출처를 조회한다. SQLite 색인은 검색을 맡고 현재 파일 소속과 가용성은 카탈로그 루트에서 다시 확인한다. 등록 치수는 추정치일 수 있다. 파일은 `RHINO_MCP_DIAGRAM_ASSET_DIR`의 manifest에 등록된 상대 경로로 찾는다.

`diagram_03-place` tool은 등록된 SVG·DWG·DXF를 블록으로 배치한다. 목적지 확인, 단위 환산, 블록 생성·재사용 및 변경 확인은 [공용 배치 경로](../asset/SPEC.md#모델-에셋-준비등록배치)를 사용한다. 지정한 삽입점은 대상 공간의 단위를 따르며 PageSpace 크기는 저장된 벡터 블록 단위를 Layout 단위로 환산한 값에 배치 축척을 곱한다. ModelSpace와 PageSpace에서 블록 정의를 공유하고 인스턴스마다 좌표·회전·축척·소속을 기록한다.

응답의 `object_guid`로 실제 삽입 객체를 확인하고, `block_definition`과 `definition_created`로 사용한 정의를 확인한다. 결과가 유실되거나 소속 확인이 실패하면 `requires_reconciliation=true`와 확인한 객체·정의 정보를 반환한다. 재시도 전에 Rhino에서 해당 객체와 소속을 확인한다.
