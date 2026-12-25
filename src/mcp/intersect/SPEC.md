# 교차 탐색과 해결

## 범위와 판정

`intersect_01-find` tool은 `intersection_queries=2`, `intersect_02-resolve` tool은 `intersection_review=3`을 확인한다. 두 도구는 동일한 분석기에서 지정한 최상위 객체 1–512개의 닫힌 Brep·Extrusion·Mesh를 검사한다. `include_block`을 켜면 중첩 블록 배치를 월드 좌표 복사본으로 해석한다. 최대 배치 2,048개, 후보 20,000쌍, 페이지당 64쌍을 처리한다. 후속 페이지의 cursor는 문서, 형상, 배치 변환, 공차와 후보 순서에 묶인다.

Brep·Extrusion은 Brep 커널을 사용한다. 단일 셸 솔리드의 Boolean 결과가 비어 있으면 경계 교차 검사와 양쪽 경계의 위치로 분리 또는 포함을 확인한다. Mesh는 분리된 셸도 한 피연산자로 유지하며 Rhino Mesh Boolean API를 사용한다. Mesh/Brep 혼합 결과에는 임시 메싱 근사를 표시한다. 열린 형상, 방향 미확정, null 결과 등은 미지원 또는 미판정으로 남긴다.

양의 겹침 부피와 월드 형상의 완전 중복을 각각 `intersections.number`와 `duplicates.number`로 반환한다. 미판정이 섞이면 확인한 두 건수를 유지하며 `assessment=incomplete`와 `unassessed_pairs`를 표시한다. 범위 변경이나 페이지 오류로 계산을 이어갈 수 없으면 마지막 조회 근거와 오류를 반환한다.

Holon의 현재 구성원은 `inspect_02-get_objects` tool에 `scope="document"`, `group_ids=[rhino_group_id]`, `include_ids=true`를 지정해 찾는다. 구성원 GUID를 `intersect_01-find` tool에 전달한다. `include_block=false`면 블록은 검사 범위에서 빠진다.

BlockEditNew에서는 `inspect_02-get_objects` tool의 `scope="current"`로 현재 작업 구성원을 조회한다. 해당 편집 레벨에 직접 속한 솔리드 작업 GUID로 `intersect_01-find` tool을 실행한다. 하위 블록은 이 검사에서 제외한다. 일반 비교와 수정은 모델 편집 모드에서 수행한다.

## 검토와 수정

`intersect_02-resolve` tool은 같은 후보 순서에서 미판정 쌍을 건너뛰고 처음 확인한 간섭 또는 중복을 보여준다. 시작 시 `user_text`와 `user_dictionary` 조건을 주면 구성원 중 하나가 모든 조건을 만족해야 한다. 사전 조건은 `source`, `key`, `any_of`를 사용하며 없는 키는 값 조건과 일치하지 않는다. 비교 화면의 `objects[].attributes.user_strings.values`와 `objects[].user_dictionary`에서 근거를 읽는다.

일반 간섭에서는 선택한 쌍을 화면에 맞춘 뒤 두 번 축소한 맥락과 Isolate 후 같은 구도를 비교한다. 완전 중복에서는 0번과 1번의 레이어·메타데이터·소속을 격리된 형상 옆에 표시한다. 블록은 전체 배치, 내부 부재 표시와 블록 경로를 구분한다. 카메라와 선택은 대상에 유지하고 격리 종료 뒤 원래 가시성을 대조한다.

검토 ID는 연결과 현재 쌍에 묶인다. 이미 처리되거나 교체된 ID는 거절한다. 편집 직전 양쪽 형상을 재확인한다. 일반 간섭에서 선택 1·2는 해당 겹침을 절삭한다. 블록 배치는 월드 좌표 커터로 사용할 수 있다. 대상은 단일 Undo 구간에서 같은 GUID로 교체하며 속성과 그룹 소속을 보존한다. 완전 중복에서 선택 0·1은 편집 가능한 해당 문서 객체를 삭제한다. `skip`은 양쪽을 보존한다. 직접 참조하는 Scene 또는 Holon이 있으면 참조처를 표시하고 삭제를 차단한다. 중복 삭제에는 `intersection_duplicate_metadata=1`이 필요하다. User Text와 두 User Dictionary의 전체 값을 비교할 수 없으면 삭제를 거절한다.

절삭 후에는 확인된 객체 GUID와 커터의 배치 경로로 같은 쌍을 재검사한다. `previous_result.recheck`에 두 핸들, 형상 CRC와 판정을 기록한다. 재검사가 누락되거나 불일치하면 일시 중지하고, null 결과는 `failed_pairs`에 남긴다. 뒤이은 조회나 캡처가 실패해도 `previous_result`의 완료된 편집과 재검사 근거를 유지한다. 완료가 불확실하면 자동 진행과 재실행을 중단한다.

[공개 도구 선언](../../../TOOL-DECLARATIONS-CURRENT.md#intersect)
