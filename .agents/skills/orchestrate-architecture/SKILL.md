---
name: orchestrate-architecture
description: "Hermes·Antigravity·Codex가 RhinoBeyond 건축 설계를 총괄하고 건물별 agy CLI 워커에 맡길 때 사용한다. 구상과 실행을 나누고 진행 중인 작업을 다른 총괄에 인계한다."
version: 5.0.0
---

# Orchestrate Architecture

프로젝트당 한 세션이 총괄한다. Hermes, Antigravity, Codex 모두 같은 [컨트롤러](scripts/orch_ctl.py)를 쓴다. 설계 판단과 검토는 총괄이 맡고, 컨트롤러가 건물별 agy CLI 기동·실행 기록·결과 검증을 맡는다. 워커로 파견된 대화는 전달받은 단계만 수행한다. 스스로 총괄을 인수하거나 다시 파견하지 않는다.

## 구상 검토와 실행 지시

**독립 Chores를 제외한 모든 설계 파견은 구상만 시키고 결과를 받는다. 총괄이 직접 읽고 보완 또는 실행을 새로 지시한다.** 건물 하나, 기존 Plan, 같은 agy 대화, 후속 수정, 피드백 반영, 익환이 실행까지 맡긴 요청에도 매번 적용한다.

1. **대상과 단계 선택** — 조회는 `status`로 끝낸다. 설계는 기본 `plan`으로 보낸다. 지시받은 새 Plan은 `plan_02-create` tool로 대상 모델을 등록하고 반환된 ID를 `--plan-id`로 지정한다. 다른 `DB pending` 후보는 건드리지 않는다. 구상에는 [Defining Goal](../rhinobeyond/references/defining-goal.md)을 적용한다. 원문에 섞인 정리도 실행 전에는 보류한다.
2. **구상 반환** — 워커는 현황을 직접 조사하고 Grounding·Goal·근거와 제안·반론·검증 방법·미결 사항을 반환한 뒤 종료한다. `PLAN_REVIEW`는 총괄 검토 대기다. 실행 바인딩, 모델·시트 변경, 저장, 창 종료, 제출은 금지한다. 조사 연결은 아래의 구상 절차를 따른다.
3. **총괄 검토** — 원문과 `proposal.plan`의 대상·회차·본문·`input_refs`, `proposal.source`의 선행 결정·피드백, `proposal.worker_reply`의 해석을 직접 대조한다. 지적이 빠지거나 가정이 사실로 바뀌지 않았는가? 보존 범위와 열린 선택이 구분되는가? 어느 도면의 어떤 차이로 성패를 가릴 수 있는가? 필드 충족이나 종료 알림만으로 실행을 넘기지 않는다.
4. **보완·실행 및 체크포인트 재개** — 구상이 미흡하면 같은 Plan에 `--action plan --review-note`로 보완을 요청한다. 충분하면 마지막 `review_run`과 채택할 제안·실행 범위·보존 조건·제출 증거를 지정해 `execute`를 파견한다. 워커는 한 턴에 최종 PDF까지 무리하게 밀어붙이지 않고, 무가구 평면 골격·2.5D 구획 스터디 완료 시점이나 대안·정합 분기점에서 저장 확인과 허가된 창 정리 후 `STATUS: CHECKPOINT`를 반환할 수 있다(`CHECKPOINT_REVIEW`). 총괄은 체크포인트 요약과 `work/` 산출물을 직접 검토한 뒤(사용자 소유 결정이면 익환에게 확인), 해당 `review_run`을 `--reviewed-run`에 넣고 `--review-note "체크포인트 검토 완료. 작업 이어서 계속 해: ..."`와 함께 다시 `--action execute`를 파견해 교체 조건에 해당하지 않으면 같은 `agy --conversation <id>` 세션에서 이어간다. 승인한 Plan과 회차가 기준이다. V2를 승인했으면 V1에서만 `next_version`으로 한 번 열고 이미 V2라면 `start`로 재개한다. 기존 PDF나 중간 저장은 V3 개설 근거가 아니다.
5. **실행 전 재확인 및 실시간 Steering** — 파견 사이에 지시·모델·회차·근거가 바뀌면 다시 구상한다. 세션이 바뀌어도 같은 원문과 최신 검토 내용을 인계한다. 현 회차가 미제출이면 그 회차에서 실행하고, 기존 제출이 있으면 검토한 `NEXT_PLAN` 초안으로 한 번만 다음 회차를 연다. `AGY_RUNNING` 도중 프로세스를 끊지 않고 방향만 미세 조정해야 할 때는 `orch steer --building <slug> --message "..."`로 `agy`의 다음 스텝(`PreInvocation`)에 실시간 지시를 주입한다.

### 독립 Chores와 별도 경로

- **`--action chores`**는 대상과 해법이 확정된 독립 정리에 한한다. 예를 들어 특정 시트의 오탈자나 명시한 중복선만 정리한다. 삭제 표시가 있어도 새 접합이나 공간 판단이 필요하면 구상으로 보낸다. 워커가 선택 필요성을 발견하면 변경 전에 `NEEDS_PLAN`으로 돌려보낸다.
- **`--action complete`**는 익환이 승인한 Plan의 완료 정리 전용이다. `plan_03-set_working` tool의 `complete`로 정리 대상을 확인하고 전용 Layout·Detail·NamedView·ClippingPlane·임시 객체를 정리·저장한 뒤 `completed_summary`·`cleanup_note`·`cleanup_confirmed=true`로 확정한다. 총괄이 DB 상태를 직접 고치거나 후속 설계까지 덧붙이지 않는다.
- 단순 직접 조회와 대화형 설계는 [RhinoBeyond](../rhinobeyond/SKILL.md)를 따른다. 다파일 이력·인벤토리 대조 등 비정형 **읽기 전용 조사**는 총괄이 직접 한다. Hermes에서 별도 조사 위임이 허용된 경우에만 [조사 지침](references/wrapper-brief.md)을 붙여 `delegate_task(group="chore-<주제>", ...)`를 쓸 수 있다. 모델을 정리하는 `--action chores`와 구별한다.

## 총괄 시작과 인계

Python 3.12 이상으로 이 스킬의 `scripts/orch_ctl.py`를 실행한다. `orch_review.py`와 `orch_runner.py`를 컨트롤러와 같은 디렉터리에 둔다. 모든 신규 agy 파견은 구상까지 자동 승인 옵션을 사용한다. 신뢰하는 프로젝트에서 허가한 작업만 파견한다. 프로젝트 루트에 기존 `.orchestrate/state.json`이 있어야 한다. 다음 예시는 Windows Bash 기준이다. `SKILL_DIR`에 지금 읽고 있는 `SKILL.md`의 상위 폴더 절대경로를 지정한다. 명령마다 새 셸을 쓰는 환경에서는 인자를 다시 전달한다.

```bash
PY="/c/Python314/python.exe"
ORCH_CTL="${SKILL_DIR:?Set SKILL_DIR}/scripts/orch_ctl.py"
ROOT="C:/WIP1/01_Portfolio/Projects/DPRK"
read_orch() { "$PY" "$ORCH_CTL" --project-root "$ROOT" "$@"; }
read_orch status --format table
read_orch status --building museum --format json
```

1. `status`로 총괄 식별자 `owner`, 건물별 상태, 실행 번호와 검토 대상을 먼저 확인한다. 한 세션의 고유 ID 앞에 `hermes:`, `antigravity:`, `codex:`를 붙인다. 환경에서 ID를 제공하지 않으면 해당 총괄 세션에서만 사용할 임의 UUID를 한 번 생성한다. 구형 도구의 도움말에 `claim`, `handoff`, `wait`가 없으면 두 버전을 섞어 쓰지 않는다.
2. 담당자가 비어 있을 때만 `read_orch claim --session "codex:$SESSION_ID"`로 맡는다. 반환된 `owner` 전체를 `OWNER`로 기억한다. 쓰기 명령은 아래처럼 이 값을 전달한다. 다른 세션의 값을 그대로 복사해 쓰지 않는다.
3. 정상 인계 시 기존 총괄이 `orch handoff --to "antigravity:$NEXT_SESSION_ID"`로 새 담당자를 지정한다. 새 총괄에 갱신된 `owner`, 원문 파일과 첨부 경로, 미결 판단을 전달한다. 이전 세션은 쓰기를 멈춘다. 같은 환경으로 돌아가도 이전 세대의 식별자는 무효다.
4. 이전 세션을 복구할 수 없고 인수가 허용된 경우에만 `read_orch claim --session "hermes:$SESSION_ID" --take-over "$PREVIOUS_OWNER"`를 사용한다. 직전 조회 값과 현재 값이 다르면 다시 조회한다. 구형 장부의 총괄은 `@0`으로 표시된다. 구버전 컨트롤러는 새 잠금을 모르므로 사용 중이면 기존 총괄과 먼저 조율한다.
5. 인수 후 다시 `status`를 읽는다. 실행 중이면 기존 `proc_id`를 기다리고, 검토 중이면 `proposal` 또는 `checkpoint`와 `review_run`을 확인한다. 인계 자체로 실행이나 새 회차를 시작하지 않는다.

```bash
orch() { read_orch --owner "$OWNER" "$@"; }
```

PowerShell에서는 다음처럼 같은 인자를 전달한다. 아래 명령의 변수는 실제 경로와 인수한 값으로 설정한다.

```powershell
& $Python $Controller --project-root $Root status --format table
& $Python $Controller --project-root $Root --owner $Owner dispatch --building museum --instruction-file $Original
& $Python $Controller --project-root $Root wait --building museum --proc-id $ProcId --timeout 300
& $Python $Controller --project-root $Root --owner $Owner verify --building museum --proc-id $ProcId
```

### 한 번에 한 단계씩

1. `dispatch`에 익환의 **같은 원문**을 `--instruction` 또는 UTF-8 `--instruction-file`로 전한다. 긴 원문은 재구성하거나 줄이지 않는다. 이미지·스케치는 파일명까지 보존해 `--feedback`, 다른 자료는 `--ref`로 전달한다. 둘 다 반복 가능하다. `--auto-feedback`은 회차의 수신 파일을 찾는다. 워커가 원본 픽셀을 직접 판독한다. 총괄은 구상과 검증 결과를 직접 읽는다.
2. `dispatch` 한 번으로 기동과 연결이 끝난다. 반환된 건물·`run_id`·`proc_id`를 확인한다. 별도로 agy를 실행하거나 `bind`하지 않는다. 한 총괄이 여러 건물을 동시에 맡길 수 있다. 응답이 끊기면 먼저 장부를 확인한다.
3. 반환된 `wait_args`를 같은 프로젝트의 컨트롤러에 전달한다. **백그라운드 완료 알림을 지원하면 대기 명령에 사용한다.** Hermes는 `terminal(background=true, notify=true)`에 이 명령을 한 번만 보낸다. Antigravity와 Codex는 해당 세션이 제공하는 터미널 완료 알림을 우선한다. 알림을 지원하지 않거나 놓쳤으면 직접 `wait`한다. 터미널의 작업 번호와 컨트롤러의 `proc_id`를 구별한다.
4. `RESULT_READY`(종료 코드 0)는 검증할 결과가 있다는 뜻이다. 같은 `proc_id`로 `verify_args`를 실행한다. `WAIT_TIMEOUT`(3)이면 같은 번호로 대기를 이어간다. `STALE_BINDING`(2)이면 현재 상태를 조회한다. 늦은 알림으로 새 실행을 검증하지 않는다. 기동·결과가 불명확하면 아래 기록을 확인하고 재파견을 보류한다.

```bash
orch dispatch --building museum --instruction-file "$ORIGINAL" --feedback "$MARKUP"
# 위 응답의 proc_id를 PROC_ID에 넣는다. 백그라운드 작업에도 같은 절대경로와 인자를 쓴다.
read_orch wait --building museum --proc-id "$PROC_ID" --timeout 300
# RESULT_READY 확인 후 현재 총괄만 검증한다.
orch verify --building museum --proc-id "$PROC_ID"
```

구버전 Hermes에서 이미 시작한 실행은 같은 프로필의 `--hermes-home "$PROFILE"`을 전역 인자로 전달한다. `DISPATCHING`에 남은 실제 Hermes 실행만 확인한 핸들로 `orch bind --bind "museum=$PROC_ID"` 후 기다린다. 기존 `AGY_RUNNING`은 바로 대기·검증한다.

다음 예시는 검토 후 필요한 단계만 선택한다. 매번 파견 후 새 번호로 대기·검증한다. `ORIGINAL`은 구상에 쓴 원문 파일이다. 인수 후에도 같은 원문 파일을 쓴다. 임시 입력은 모든 단계가 끝난 뒤 정리한다. `REVIEW_RUN`은 최신 `verify` 또는 단일 건물 `status`의 `review_run`이다.

```bash
# 근거가 부족할 때만 보완을 요청한다.
orch dispatch --building museum --action plan --instruction-file "$ORIGINAL" \
  --review-note "폐관 후 통과가 거주 영역을 침범하지 않는지 판별할 평면 경계와 반론을 보완해."
```

```bash
# 보완본까지 검토해 충분할 때 별도로 실행시킨다.
orch dispatch --building museum --action execute --reviewed-run "$REVIEW_RUN" \
  --instruction-file "$ORIGINAL" --review-note "야외 오프닝과 브릿지는 유지하고 폐관 경계를 적용해. 먼저 무가구 평면·2.5D 구획 스터디 후 체크포인트로 보고해."

# 워커가 CHECKPOINT_REVIEW를 반환하면 총괄이 검토 후 같은 agy 세션에 계속 진행을 지시한다.
orch dispatch --building museum --action execute --reviewed-run "$CHECKPOINT_RUN" \
  --instruction-file "$ORIGINAL" --review-note "구획 스터디 검토 완료. 작업 이어서 계속 해 — 3D 본 모델링과 최종 A4 평·단면 PDF로 제출해."

# 실행 중인 agy 세션을 종료하지 않고 다음 스텝에 실시간 지시를 주입할 때 사용한다.
orch steer --building museum --message "서측 벽체는 유지하고 중앙 코어 유효폭만 먼저 조정해."
```

### 세션 유지 · 실시간 Steering · 창 정리

- 한 Plan의 `plan` → `execute` → `CHECKPOINT_REVIEW` 재개 → 후속 피드백 회차는 대화가 남아 있고 교체 조건에 해당하지 않으면 같은 `agy --conversation <id>` 대화를 이어 쓴다. 다른 Plan으로 전환하거나 `DONE` 뒤에는 새 대화를 쓴다. 수동 세션은 종료 확인 후 `--adopt-agy-id`로 인수한다.
- **구상과 보완**에서는 창을 쓰지 않았으면 연결 관리 호출도 하지 않는다. 이번 읽기 전용 파견이 직접 확보한 전용 beyond 연결만 진행 중·미확정 작업이 없을 때 `connect_04-disconnect` tool로 해제하고 `released=true`를 확인한다. 창을 사용했다면 창 유지와 해제 여부를 보고한다. 기존 사용자·공용 연결, Terminal과 대화형 세션은 그대로 둔다.
- **비대화형 실행**에서는 `execute`(중간 검토 포함)·`chores`·`complete`의 변경을 `script_04-save_document` tool로 저장하고 성공을 확인한다. 응답 전에 종료가 허가된 작업 창만 `connect_05-close_session` tool로 닫는다. 종료 요청 자체에도 저장이 포함된다. 저장·종료가 미확정이면 [연결 복구](../rhinobeyond/references/connection.md)를 따른다.
- **400스텝 이상**이면 다음 일반 파견에서 대화를 교체한다. 진행 중인 프로세스를 중단하지 않는다. 스텝이 확인되면 0도 실측값이다. 계측할 수 없는 경우에만 14 MiB 이상을 보조 기준으로 쓴다. 별도 한도는 하위 명령 앞에 `--step-rollover-limit N`을 일관되게 적용한다. `--no-rollover`와 완료 정리는 자동 교체에서 제외한다.
- `DISPATCHING`은 준비 완료, `AGY_RUNNING`은 핸들 연결 상태다. 같은 건물·대화를 중복 기동하지 않는다. 진행 중 방향 수정은 `orch steer`로 주입하고, 오파견은 소유 핸들을 확인해 중단 권한이 있을 때만 정리한다.

## 결과 판정과 인계

항상 `plan_id(플랜 이름)`으로 표기한다. 지시받지 않은 `DB pending`은 미착수 후보이며 예약이나 착수로 보고하지 않는다.

| 반환 상태 | 총괄의 조치 |
|---|---|
| `PLAN_REVIEW` | 구상과 근거를 검토한다. 이전 PDF는 참고 자료다. `PLAN_REVIEW_STALE`이면 재구상한다. |
| `CHECKPOINT_REVIEW` | 중간 저장(`SAVE: OK`)과 체크포인트 요약·`work/` 스터디 산출물을 검토한다. 사용자 소유 결정이 없으면 `--action execute --reviewed-run <run_id> --review-note "작업 이어서 계속 해: ..."`로 검토한 회차를 이어간다. 사용자 결정은 익환에게 확인한다. `CHECKPOINT_REVIEW_STALE`이면 기존 기록을 유지하고 다시 구상한다. |
| `NEEDS_PLAN` | 설계 판단이 필요해 멈춘 사유를 확인하고 구상부터 다시 지시한다. |
| `CHORES_DONE` | PDF 없는 정리의 저장과 확인 결과를 보고한다. |
| `SUBMITTED` | `SAVE`·`SHEETS`·`PDF`, 해당 회차 경로·실재·매수·용지·해시·DB 참조와 경고를 확인한다. 이번 PDF를 익환에게 열어 주고 핵심 결과를 보고한다. |
| `BLOCKED_USER` | 원본·문제 위치와 이유를 확인한다. 마크업 판독은 크롭 포함 두 번까지 시도한다. 사용자 결정이 필요하면 자료를 열어 주고 번호를 붙여 묻는다. |
| `FAILED` | 검증 기록과 실제 상태를 대조한다. 변경 결과가 미확정이면 반복 실행하지 않는다. |
| `DONE` | 승인된 정리와 DB `completed`, 활성 대화 해제를 확인한다. |

설계·도면·픽셀 검수, 저장과 문서별 창 정리는 [RhinoBeyond](../rhinobeyond/SKILL.md)와 `context_01-get_policy` tool을 따른다. 프로세스 수만으로 저장·검수 성공을 판정하지 않는다.

## 기록 위치

- **설계 기록**은 `modeling/.rhinobeyond/scene.sqlite3`에 둔다. 컨트롤러는 읽기 전용으로 조회한다. 구버전 저장 폴더가 남아 있으면 파견을 보류하고 두 경로와 장부의 DB·산출물 참조를 대조한다. 사용자 자료를 자동 이동하거나 병합하지 않는다.
- **실행 기록**은 `.orchestrate/runs/<proc_id>/`에 남긴다. `launch.json`은 기동 시도, `started.json`은 워커 PID, `result.json`은 종료 시각·종료 코드·응답, `runner.log`는 오류 진단용이다. `RUN_UNCONFIRMED`가 지속되면 같은 실행의 파일과 프로세스를 대조한다. 결과 파일이 없거나 손상되었으면 장부를 유지하고 중복 실행을 막는다. 기존 Hermes 기록만 해당 프로필의 `logs/process-results/<proc_id>.json`에서 읽는다. 실행 기록과 임시 프롬프트에는 프로젝트 자료가 포함될 수 있어 외부에 공유하지 않는다.
- **총괄 장부**는 `.orchestrate/state.json`이다. 건물별 `plan_id`·`rhino_file`·`version_no`·`expected_action`·`status`·`run_id`·`proc_id`·`agy_conversation_id`·`last_verify_log`·`last_pdf_path`와 `progress`를 원자적으로 갱신한다. `progress[].wrapper`에는 지시 요지, `progress[].cli`에는 해당 결과를 남긴다. 검토 대상은 식별자·경로·비교값으로 연결하고 본문을 복사하지 않는다. `last_pdf_path`는 같은 Plan의 마지막 제출 때만 갱신한다.
- 총괄 메모와 조사 결과는 `.orchestrate/YYYY/MM/DD/<session_id>/ledger.md`와 `chores/`에 둔다. 프로젝트 밖에 장부나 사본을 두지 않는다. `dispatch`의 일회용 OS Temp 프롬프트는 결과 확인 후 정리하며 `brief/`에 보관하지 않는다.
- **회차 산출물**은 `modeling/.rhinobeyond/produced/<file_id>/.../<plan_id>/<NN>/`에 둔다. 루트는 PDF·요약, `brief/`는 작업자료, `Feedback/`은 사용자 마크업 수신 전용, `work/`는 중간물, `verify/`는 검증 증적이다. 구상·미바인딩 검증은 `.orchestrate/verify_fallback/`에 기록한다. 로그를 지우거나 미착수 폴더를 선점하지 않는다.

스킬 변경 후에는 [운영 자료 정렬 및 검증](README.md#변경-후-프로젝트-운영-자료-정렬-및-검증)을 따른다.
