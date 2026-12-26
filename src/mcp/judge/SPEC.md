# Judge 계약

이 모듈은 제출 PDF·피드백 마크업·뷰포트 배지·평면 구역·지시 및 보고 주장에 대한 로컬 결정론적 사전 계측과 OpenGateway Decisions(`sionic-ai/decider-4b`, `sionic-ai/jev-omni`) 판독 도구를 소유한다.

## 경계와 안전 규칙

- 로컬 코드로 계산할 수 있는 사실(파일 SHA-256, A4 규격·방향, 픽셀 점유율·암부 비율, 페이지 번호 밀림 정렬, 차분·색상 마크업 좌표, `unassessed_pairs`, 플롯박스 초과 치수, 레이어 명명 정규식, `.rhinobeyond/scene.sqlite3` 참조 파일 실존 여부)을 먼저 계산한다. 판독 요청에는 국소 크롭 외에도 페이지·피드백 개요, 배지 화면, 선택한 기준 이미지, 지시·후보·보고문, 로컬 사실과 Plan 요약이 포함될 수 있다.
- 모든 파일 입력(`pdf_path`, `previous_pdf_path`, `receipt_path`, `feedback_path`, `base_path`, `after_path`, `image_path`, `request.images`, `request.videos`)은 `RHINOBEYOND_PROJECT_ROOT` 기준 상대경로만 허용하며 `managed_paths.project_path`로 상위 경로 탈출과 심볼릭 링크/정션을 차단한다.
- 생성되는 300dpi 크롭 PNG는 현재 연결의 관리형 임시 캡처 폴더(`capture_directory("temp")`) 아래 `judge_*` 하위 폴더에 기록하고 프로젝트 상대경로로 반환해 `capture_05-zoom_image` tool과 호환한다.
- `.rhinobeyond/scene.sqlite3` 조회는 항상 읽기 전용 URI(`?mode=ro`)와 `PRAGMA query_only=ON`만 사용하며 Rhino 문서나 모델 DB를 변경하지 않는다.
- 본체와 단독 MCP, CLI는 전송 여부를 입력받지 않는다. 입력·경로·용량 검증을 통과한 판독 요청은 OpenGateway `POST /v1/decisions`로 바로 전송한다. PDF·피드백 검수 한 번에 여러 요청이 발생할 수 있으며, 실패한 요청을 자동 재전송하지 않는다.
- `judge_02-inspect_pdf` tool의 `pages` 생략·null은 전체, 명시한 목록은 1~64개다. 본체는 빈 배열을 스키마에서 거절하고 단독 실행기는 빈 선택에 `invalid_page`를 반환한다. `inspected_pages=[]`는 사람이 확인한 쪽이 없다는 의미다. 검증된 페이지별 판독 응답만 순서대로 영수증 범위에 포함하며 차분 판독은 사용량에만 추가한다. 모든 요청이 성공해야 영수증을 쓴다. 실패 시 기존 영수증이나 남아 있는 크롭은 이번 검수 완료를 증명하지 않는다.
- `judge_05-audit_claims` tool의 DB 조회에서 `found`는 Plan 존재를 뜻한다. 지정 또는 활성 회차 행이 있을 때만 `inspected_version_no`를 기록한다. 행이 없으면 `deterministic_facts.issues`와 `review_queue`에 `plan_version_not_found`와 `version_no`를 넣고 Plan 질문과 요약을 제외한다. 회차 행의 빈 필드는 판독 대상이다. 독립적인 후보·보고문 질문은 유지하며 질문이 없으면 외부 호출 없이 `mode: "local_only"`를 반환한다.
- 오프라인 테스트에서는 `RHINOBEYOND_TEST_ROOT`가 설정되고 `RHINOBEYOND_JUDGE_ALLOW_SEND != "1"`이면 자격 증명과 네트워크에 접근하기 전에 `offline_test_guard` 오류를 반환한다.
- 반환된 확률은 모델 추정치이며 고정 임계값으로 자동 합격·불합격을 판정하지 않고 `review_queue`와 근거 크롭·객체 GUID를 제공한다. 최종 시각 판정은 `capture_05-zoom_image` tool 및 에이전트 이미지 읽기 도구를 통한 실제 픽셀 확인으로 확정한다.
