# rb-judge (RhinoBeyond OpenGateway 사전 검수 CLI · 단독 MCP 래퍼)

`rb-judge`(`src/jev/`)는 본체 `rhinobeyond.judge` 모듈을 공유하는 **독립 PowerShell CLI 및 단독 stdio MCP 실행기**다.

- 본체 `rhinobeyond` MCP(`src/mcp`)에는 이미 동일한 5종 공개 도구(`judge_01-review` ~ `judge_05-audit_claims` tool)가 통합되어 있으며, Rhino 연결 없이 로컬 PDF·피드백 이미지·`.rhinobeyond/scene.sqlite3`만으로 사전 검수를 실행하거나 회귀 실험할 때 `rb-judge`를 사용한다.
- `.rhinobeyond/scene.sqlite3`는 읽기 전용(`?mode=ro` + `PRAGMA query_only=ON`)으로 연다. SHA-256, 용지 규격, 여백·암부 픽셀 비율, 페이지 밀림, `unassessed_pairs`, 플롯박스 초과량, 레이어 규약은 로컬에서 계산한다. OpenGateway 판독에는 질문에 따라 국소 크롭과 도면·피드백 개요, 배지 화면, 지시·보고문, 로컬 점검 결과와 Plan 요약이 포함될 수 있다.
- 확률값은 모델 추정치이며 임의 커트라인(`0.75` 등)으로 자동 합격·불합격을 판정하지 않고, 확인 우선순위(`review_queue`)와 크롭 경로·Rhino GUID 매핑 근거를 반환한다.

## 1. 바로 실행하기 (PowerShell CLI)

CLI와 MCP 모두 입력·경로·용량 검증을 통과한 판독 요청을 OpenGateway로 바로 전송한다. 호출할 때 전송 여부를 선택할 수 없다. PDF·피드백 검수는 여러 요청으로 나뉠 수 있으며, 실패한 요청을 자동 재전송하지 않는다.

`pdf`에서 `--pages`를 생략하면 전체를 검사한다. 옵션만 쓰거나 빈 문자열·쉼표만 주면 `invalid_page`로 종료한다. 단독 stdio의 `pages: null`은 전체 선택이며 `pages: []`는 거절한다. 흰색 페이지도 선택하면 검사한다. `--inspected-pages`에는 사람이 직접 확인한 쪽을 적는다. 모델이 판독한 쪽은 영수증의 `evaluated_pages`에서 확인한다. 판독 도중 실패하면 새 영수증을 쓰지 않으므로 기존 영수증을 이번 결과로 사용하지 않는다.

`claims`와 `judge_05-audit_claims` tool에서 `found`는 Plan 자체의 존재를 뜻한다. 지정 회차나 기본 활성 회차가 없으면 `inspected_version_no`를 생략하고 `review_queue`에 `plan_version_not_found`와 회차 번호를 표시한다. 회차 기록을 확인한 뒤 다시 검수한다. 이때도 후보 항목이나 보고문이 있으면 해당 질문을 전송한다. 질문이 없으면 외부 호출 없이 `mode: "local_only"`를 반환한다.

```powershell
# 1) 제출 PDF 레이아웃·축척·주석 300dpi 크롭 검수 + 이전 버전 회귀 비교
./src/jev/rb-judge.cmd pdf "C:/WIP1/01_Portfolio/Projects/DPRK/modeling/.rhinobeyond/produced/.../03/제출03.pdf" `
  --previous "C:/WIP1/01_Portfolio/Projects/DPRK/modeling/.rhinobeyond/produced/.../02/제출02.pdf" `
  --pages 1,5 --inspected-pages 7,9

# 2) 피드백 마크업 이미지 ROI 자동 추출·손글씨 판독성 점검 + 수정본 반영 비교
./src/jev/rb-judge.cmd feedback "C:/WIP1/.../02/Feedback/01_제출01.png" `
  --after "C:/WIP1/.../03/제출02.pdf" --after-page 1

# 3-A) 뷰포트 번호 배지(capture_03 / capture_04 labels=true) 결함 객체 Rhino GUID 특정
./src/jev/rb-judge.cmd view "C:/.../labeled_view.png" `
  --mode badge_pinpoint --legend "C:/.../labels_legend.json"

# 3-B) 평면도 5개 국소 구역(nw, ne, sw, se, core) 밀도·출입문 점검
./src/jev/rb-judge.cmd view "C:/.../제출03.pdf" --mode plan_zones --page 2

# 4) 지시 범위 분류 + 완료 보고 과장 주장 & scene.sqlite3 읽기 전용 교차 감사 (decider-4b)
./src/jev/rb-judge.cmd claims "C:/.../claims_spec.json"

# 5) 저수준 Decisions JSON 직접 호출
./src/jev/rb-judge.cmd src/jev/examples/scope.json
```

## 2. 단독 stdio MCP 서버로 붙일 때 (네이밍 주의)

본체 `rhino` / `rhinobeyond` MCP 없이 단독으로만 `rb-judge`를 등록할 때는 서버 키에 **더블 언더바(`__`)를 쓰지 않는다**(클라이언트 하네스가 `mcp__<server>__<tool>` 구분자로 `__`를 사용하므로 `rb_judge`처럼 단일 언더바 또는 하이픈만 사용).

```toml
[mcp_servers.rb_judge]
command = 'C:\TOOL\Rhino\mcp\RhinoBeyond\src\engine\.venv\Scripts\python.exe'
args = ['-E', '-s', '-B', '-X', 'utf8', 'C:\TOOL\Rhino\mcp\RhinoBeyond\src\jev\rb_judge.py', '--stdio', '--media-root', 'C:\WIP1\01_Portfolio\Projects']
startup_timeout_sec = 30.0
tool_timeout_sec = 120.0
```

## 3. 오프라인 테스트 실행

```powershell
& ./data/development/.venv/Scripts/python.exe -E -s -B -X utf8 -m pytest -q src/jev/tests
```

자격 증명(`OpenGatewayToken.ps1`)과 외부 HTTPS 접근을 차단(`offline_test_guard` 및 `_post` 목킹)한 상태에서 스키마·바이트 한도·로컬 픽셀 계측·DP 페이지 정렬·읽기 전용 SQLite·MCP stdio 도구 등록을 검증한다.
