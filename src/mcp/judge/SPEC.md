# Judge 계약

이 모듈은 제출 PDF·피드백 마크업·뷰포트 배지·평면 구역·지시 및 보고 주장에 대한 로컬 결정론적 사전 계측과 OpenGateway Decisions(`sionic-ai/decider-4b`, `sionic-ai/jev-omni`) 판독 도구를 소유한다.

## 경계와 안전 규칙

- 로컬 코드로 계산할 수 있는 사실(파일 SHA-256, A4 규격·방향, 픽셀 점유율·암부 비율, 페이지 번호 밀림 정렬, 차분·색상 마크업 좌표, `unassessed_pairs`, 플롯박스 초과 치수, 레이어 명명 정규식, `.almond/scene.sqlite3` 참조 파일 실존 여부)을 먼저 계산하고, 시각·의미 해석 질문만 국소 크롭 또는 구조화 상태로 모델에 전달한다.
- 모든 파일 입력(`pdf_path`, `previous_pdf_path`, `receipt_path`, `feedback_path`, `base_path`, `after_path`, `image_path`, `request.images`, `request.videos`)은 `ALMOND_PROJECT_ROOT` 기준 상대경로만 허용하며 `managed_paths.project_path`로 상위 경로 탈출과 심볼릭 링크/정션을 차단한다.
- 생성되는 300dpi 크롭 PNG는 현재 연결의 관리형 임시 캡처 폴더(`capture_directory("temp")`) 아래 `judge_*` 하위 폴더에 기록하고 프로젝트 상대경로로 반환해 `capture_05-zoom_image` tool과 호환한다.
- `.almond/scene.sqlite3` 조회는 항상 읽기 전용 URI(`?mode=ro`)와 `PRAGMA query_only=ON`만 사용하며 Rhino 문서나 모델 DB를 변경하지 않는다.
- 본체와 단독 MCP, CLI는 전송 여부를 입력받지 않는다. 입력·경로·용량 검증을 통과한 판독 요청은 OpenGateway `POST /v1/decisions`로 바로 전송한다. PDF·피드백 검수 한 번에 여러 요청이 발생할 수 있으며, 실패한 요청을 자동 재전송하지 않는다.
- `judge_05-audit_claims` tool은 후보 항목·보고문·조회된 Plan에서 판독 질문이 생성되지 않으면 외부 호출 없이 로컬 점검 결과를 반환한다. 이때 `mode: "local_only"`는 응답에만 표시된다.
- 오프라인 테스트에서는 `ALMOND_TEST_ROOT`가 설정되고 `ALMOND_JUDGE_ALLOW_SEND != "1"`이면 자격 증명과 네트워크에 접근하기 전에 `offline_test_guard` 오류를 반환한다.
- 반환된 확률은 모델 추정치이며 고정 임계값으로 자동 합격·불합격을 판정하지 않고 `review_queue`와 근거 크롭·객체 GUID를 제공한다. 최종 시각 판정은 `capture_05-zoom_image` tool 및 에이전트 이미지 읽기 도구를 통한 실제 픽셀 확인으로 확정한다.
