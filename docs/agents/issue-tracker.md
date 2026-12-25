# 이슈 운영

이슈와 명세는 개인 포크 `hongikkaan/almond-mcp`의 GitHub Issues에 둔다. `gh issue`에는 항상 `--repo hongikkaan/almond-mcp`를 붙이고, REST에서는 `repos/hongikkaan/almond-mcp/` 경로를 사용한다.

**PRs as a request surface: no.**

## 기본 작업

- 발행은 `gh issue create --repo hongikkaan/almond-mcp --title "제목" --body-file issue.md`로 한다. 여러 줄 본문과 댓글은 `--body-file`로 전달한다.
- 번호로 조회할 때는 `gh issue view "$ticketNumber" --repo hongikkaan/almond-mcp --json number,title,body,labels,comments`를 쓴다. 목록은 `gh issue list --repo hongikkaan/almond-mcp`에 필요한 `--state`와 `--label`을 붙인다.
- 분류는 `gh issue edit "$ticketNumber" --repo hongikkaan/almond-mcp --add-label needs-triage`처럼 기록한다. 분류를 바꿀 때는 `--remove-label`도 사용한다. [라벨 기준](triage-labels.md)
- 닫기 전에 `gh issue comment "$ticketNumber" --repo hongikkaan/almond-mcp --body-file resolution.md`로 사유를 남긴다. 닫기는 `gh issue close "$ticketNumber" --repo hongikkaan/almond-mcp`로 한다.
- Evolving 안건은 기존 `wip/` 합의와 승인 절차를 따른다. [협의 문서 규칙](../../AGENTS.md#협의-문서-wip)

## Wayfinding operations

상위 이슈 하나에 `wayfinder:map`을 붙인다. 결정 티켓은 해당 이슈의 GitHub 하위 이슈로 연결하고 유형 라벨을 하나 붙인다. 티켓을 모두 만든 뒤 GitHub의 기본 `blocked by` 관계를 설정한다. [Wayfinder 라벨](triage-labels.md#wayfinder)

`gh` 2.83.2에서는 관계를 REST로 설정한다. 아래 변수는 생성된 상위 이슈, 하위 이슈, 선행 이슈의 번호다. 관계를 설정하는 요청 본문에는 REST 응답의 숫자형 `id`를 넣는다.

```powershell
$ticketId = gh api "repos/hongikkaan/almond-mcp/issues/$ticketNumber" --jq '.id'
gh api --method POST "repos/hongikkaan/almond-mcp/issues/$mapNumber/sub_issues" -F "sub_issue_id=$ticketId"

$blockerId = gh api "repos/hongikkaan/almond-mcp/issues/$blockerNumber" --jq '.id'
gh api --method POST "repos/hongikkaan/almond-mcp/issues/$ticketNumber/dependencies/blocked_by" -F "issue_id=$blockerId"
```

착수할 티켓은 `gh api --paginate "repos/hongikkaan/almond-mcp/issues/$mapNumber/sub_issues"`에서 상위 이슈에 표시된 순서로 고른다. 열린 미배정 티켓 중 `gh api --paginate "repos/hongikkaan/almond-mcp/issues/$ticketNumber/dependencies/blocked_by" --jq '.[] | select(.state == "open") | .number'`로 조회한 열린 선행 이슈가 없는 첫 티켓을 선택한다. 조회 오류가 나면 상태를 확인한 뒤 선택한다.

착수할 때 `gh issue edit "$ticketNumber" --repo hongikkaan/almond-mcp --add-assignee '@me'`로 담당자를 먼저 지정한다. 결론은 하위 이슈에 댓글로 기록하고 이슈를 닫는다. 상위 이슈의 최신 본문을 읽고 `Decisions so far`에 결론 한 줄과 티켓 제목 링크를 추가한다.

관계 API는 GitHub 공식 문서를 따른다. [하위 이슈](https://docs.github.com/en/rest/issues/sub-issues), [이슈 의존 관계](https://docs.github.com/en/rest/issues/issue-dependencies)
