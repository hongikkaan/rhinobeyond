---
name: orchestrate-architecture
description: "Hermes architect 총괄이 건물 하나 또는 여러 건물의 RhinoBeyond 설계를 agy에 맡길 때 사용한다. 구상 반환과 총괄 검토를 거쳐 별도로 실행을 지시하고 회차별 제출을 검증한다."
version: 4.1.0
---

# Orchestrate Architecture

한 `architect` 세션이 총괄한다. `/new`는 새 작업 단위다. [컨트롤러](scripts/orch_ctl.py)가 현황·파견 준비·프로세스 연결·결과 검증을 맡고, 총괄이 Hermes `terminal(background=true, notify=true)`로 `agy -p`를 직접 기동한다. 건물별 중간 래퍼를 두지 않는다.

## 구상 검토와 실행 지시

**독립 Chores를 제외한 모든 설계 파견은 구상만 시키고 결과를 받는다. 총괄이 직접 읽고 보완 또는 실행을 새로 지시한다.** 건물 하나, 기존 Plan, 같은 agy 대화, 후속 수정, 피드백 반영, 익환이 실행까지 맡긴 요청에도 매번 적용한다.

1. **대상과 단계 선택** — 조회는 `status`로 끝낸다. 설계는 기본 `plan`으로 보낸다. 지시받은 새 Plan은 `plan_02-create` tool로 대상 모델을 등록하고 반환된 ID를 `--plan-id`로 지정한다. 다른 `DB pending` 후보는 건드리지 않는다. 구상에는 [Defining Goal](../rhinobeyond/references/defining-goal.md)을 적용한다. 원문에 섞인 정리도 실행 전에는 보류한다.
2. **구상 반환** — 워커는 현황을 직접 조사하고 Grounding·Goal·근거와 제안·반론·검증 방법·미결 사항을 반환한 뒤 종료한다. `PLAN_REVIEW`는 총괄 검토 대기다. 실행 바인딩, 모델·시트 변경, 저장, 제출을 요구하지 않는다.
3. **총괄 검토** — 원문과 `proposal.plan`의 대상·회차·본문·`input_refs`, `proposal.source`의 선행 결정·피드백, `proposal.worker_reply`의 해석을 직접 대조한다. 지적이 빠지거나 가정이 사실로 바뀌지 않았는가? 보존 범위와 열린 선택이 구분되는가? 어느 도면의 어떤 차이로 성패를 가릴 수 있는가? 필드 충족이나 종료 알림만으로 실행을 넘기지 않는다.
4. **보완·실행 및 체크포인트 재개** — 구상이 미흡하면 같은 Plan에 `--action plan --review-note`로 보완을 요청한다. 충분하면 마지막 `review_run`과 채택할 제안·실행 범위·보존 조건·제출 증거를 지정해 `execute`를 파견한다. 워커는 한 턴에 최종 PDF까지 무리하게 밀어붙이지 않고, 무가구 평면 골격·2.5D 구획 스터디 완료 시점이나 대안·정합 분기점에서 저장 및 Rhino 창 종료 후 `STATUS: CHECKPOINT`를 반환할 수 있다(`CHECKPOINT_REVIEW`). 총괄은 체크포인트 요약과 `work/` 산출물을 직접 검토한 뒤(사용자 소유 결정이면 익환에게 확인), 해당 `review_run`을 `--reviewed-run`에 넣고 `--review-note "체크포인트 검토 완료. 작업 이어서 계속 해: ..."`와 함께 다시 `--action execute`를 파견해 **같은 `agy --conversation <id>` 세션**에서 다음 단계를 이어가게 한다.
5. **실행 전 재확인 및 실시간 Steering** — 파견 사이에 지시·모델·회차·근거가 바뀌면 다시 구상한다. 세션이 바뀌어도 같은 원문과 최신 검토 내용을 인계한다. 현 회차가 미제출이면 그 회차에서 실행하고, 기존 제출이 있으면 검토한 `NEXT_PLAN` 초안으로 한 번만 다음 회차를 연다. `AGY_RUNNING` 도중 프로세스를 끊지 않고 방향만 미세 조정해야 할 때는 `orch steer --building <slug> --message "..."`로 `agy`의 다음 스텝(`PreInvocation`)에 실시간 지시를 주입한다.

### 독립 Chores와 별도 경로

- **`--action chores`**는 대상과 해법이 확정된 독립 정리에 한한다. 예를 들어 특정 시트의 오탈자나 명시한 중복선만 정리한다. 삭제 표시가 있어도 새 접합이나 공간 판단이 필요하면 구상으로 보낸다. 워커가 선택 필요성을 발견하면 변경 전에 `NEEDS_PLAN`으로 돌려보낸다.
- **`--action complete`**는 익환이 승인한 Plan의 완료 정리 전용이다. `plan_03-set_working` tool의 `complete`로 정리 대상을 확인하고 전용 Layout·Detail·NamedView·ClippingPlane·임시 객체를 정리·저장한 뒤 `completed_summary`·`cleanup_note`·`cleanup_confirmed=true`로 확정한다. 총괄이 DB 상태를 직접 고치거나 후속 설계까지 덧붙이지 않는다.
- 단순 직접 조회와 대화형 설계는 [RhinoBeyond](../rhinobeyond/SKILL.md)를 따른다. 다파일 이력·인벤토리 대조 등 비정형 **읽기 전용 조사**에만 [조사 지침](references/wrapper-brief.md)을 붙여 `delegate_task(group="chore-<주제>", ...)`를 사용한다. 모델을 정리하는 `--action chores`와 구별한다.

## Hermes에서 파견하는 법

`--project-root`에는 프로젝트 루트를 준다. 스크립트와 프로필 위치가 다르면 `--hermes-home`에 실제 프로필을 지정한다. 아래는 Windows의 Hermes 셸 예시다. 프로젝트·건물·지시·프로세스 값은 해당 작업의 값으로 바꾼다.

```bash
PY="/c/Python314/python.exe"
ORCH_CTL="C:/Users/hopho/.agents/skills/orchestrate-architecture/scripts/orch_ctl.py"
ROOT="C:/WIP1/01_Portfolio/Projects/DPRK"
PROFILE="C:/Users/hopho/AppData/Local/hermes/profiles/architect"
orch() { "$PY" "$ORCH_CTL" --project-root "$ROOT" --hermes-home "$PROFILE" "$@"; }
orch status --format table
orch status --building museum --format json
```

### 한 번에 한 단계씩

1. `dispatch`에 익환의 **같은 원문**을 `--instruction` 또는 UTF-8 `--instruction-file`로 전한다. 긴 원문은 재구성하거나 줄이지 않는다. 이미지·스케치는 파일명까지 보존해 `--feedback`, 다른 자료는 `--ref`로 전달한다. 둘 다 반복 가능하다. `--auto-feedback`은 회차의 수신 파일을 찾는다. 워커가 원본 픽셀을 직접 판독한다. 총괄은 `vision_analyze`·크롭 제작·전체 PDF·트랜스크립트·DB 덤프 대신 해당 구상과 검증 결과를 읽는다.
2. 반환된 `launch_command`를 해당 `workdir`에서 Hermes `terminal(command=..., workdir=..., background=true, notify=true)`로 한 번만 기동한다. `--print-timeout`은 지정하지 않는다. `proc_id`를 받은 턴에 바로 `bind`하고 폴링 없이 완료 알림을 기다린다. 서로 다른 건물은 병렬로 기동할 수 있다. 장부 쓰기는 총괄이 순서대로 한다. `--bind`는 여러 쌍을 한 번에 받는다.
3. 알림이 오면 해당 건물의 일치하는 `proc_id`로 `verify`한다. 결과가 아직 없거나 agy가 살아 있으면 연결을 유지하고 실제 종료를 확인한다. `verify`의 상태를 판독한 뒤 다음 단계를 결정한다.

```bash
# 첫 구상만 준비한다.
orch dispatch --building museum --instruction-file "$ORIGINAL" --feedback "$MARKUP"
# 위 launch_command를 기동해 받은 핸들로 연결한다.
orch bind --bind "museum=$PROC_ID"
# 해당 핸들의 종료 알림을 받은 뒤 실행한다.
orch verify --building museum --proc-id "$PROC_ID"
```

다음 두 명령은 **검토 후 택하는 서로 다른 예시**다. 하나를 파견할 때마다 위 기동·연결·검증 절차를 새로 밟는다. `ORIGINAL`은 구상에 쓴 원문 파일이다. 임시 입력을 썼다면 같은 원문이 필요한 단계를 마친 후 정리한다. `REVIEW_RUN`은 최신 `verify` 또는 단일 건물 `status`의 `review_run`이다.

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

- 한 Plan의 `plan` → `execute` → `CHECKPOINT_REVIEW` 재개 → 후속 피드백 회차는 모두 같은 `agy --conversation <id>` 대화를 이어 쓴다. 다른 Plan으로 전환하거나 `DONE` 뒤에는 새 대화를 쓴다. 수동 세션은 종료 확인 후 `--adopt-agy-id`로 인수한다.
- **비대화형 CLI 창 닫기**: 최대 10개 건물을 병렬 운용할 때 메모리 고갈을 막기 위해 워커는 `plan`·`execute`(`CHECKPOINT` 및 `SUBMITTED`)·`chores`·`complete` 모든 단계의 응답 직전(변경이 있으면 `script_04-save_document` 저장 확인 직후)에 반드시 `connect_05-close_session` tool로 해당 Rhino 창을 닫는다.
- **400스텝 이상**이면 다음 일반 파견에서 대화를 교체한다. 진행 중인 프로세스를 중단하지 않는다. 스텝이 확인되면 0도 실측값이다. 계측할 수 없는 경우에만 14 MiB 이상을 보조 기준으로 쓴다. 별도 한도는 하위 명령 앞에 `--step-rollover-limit N`을 일관되게 적용한다. `--no-rollover`와 완료 정리는 자동 교체에서 제외한다.
- `DISPATCHING`은 준비 완료, `AGY_RUNNING`은 핸들 연결 상태다. 같은 건물·대화를 중복 기동하지 않는다. 진행 중 방향 수정은 `orch steer`로 주입하고, 오파견은 소유 핸들을 확인해 중단 권한이 있을 때만 정리한다.

## 결과 판정과 인계

항상 `plan_id(플랜 이름)`으로 표기한다. 지시받지 않은 `DB pending`은 미착수 후보이며 예약이나 착수로 보고하지 않는다.

| 반환 상태 | 총괄의 조치 |
|---|---|
| `PLAN_REVIEW` | 구상과 근거를 검토한다. 이전 PDF는 참고 자료다. `PLAN_REVIEW_STALE`이면 재구상한다. |
| `CHECKPOINT_REVIEW` | 중간 저장(`SAVE: OK`)과 체크포인트 요약·`work/` 스터디 산출물을 검토한다. 사용자 소유 결정이 없으면 `--action execute --reviewed-run <run_id> --review-note "작업 이어서 계속 해: ..."`로 같은 세션을 이어가게 하고, 사용자 컨펌이 필요한 대안 선택이면 익환에게 확인 후 재개한다. |
| `NEEDS_PLAN` | 설계 판단이 필요해 멈춘 사유를 확인하고 구상부터 다시 지시한다. |
| `CHORES_DONE` | PDF 없는 정리의 저장과 확인 결과를 보고한다. |
| `SUBMITTED` | `SAVE`·`SHEETS`·`PDF`, 해당 회차 경로·실재·매수·용지·해시·DB 참조와 경고를 확인한다. 이번 PDF를 익환에게 열어 주고 핵심 결과를 보고한다. |
| `BLOCKED_USER` | 원본·문제 위치와 이유를 확인한다. 마크업 판독은 크롭 포함 두 번까지 시도한다. 사용자 결정이 필요하면 자료를 열어 주고 번호를 붙여 묻는다. |
| `FAILED` | 검증 기록과 실제 상태를 대조한다. 변경 결과가 미확정이면 반복 실행하지 않는다. |
| `DONE` | 승인된 정리와 DB `completed`, 활성 대화 해제를 확인한다. |

설계·도면·픽셀 검수, 저장과 문서별 창 정리는 [RhinoBeyond](../rhinobeyond/SKILL.md)와 `context_01-get_policy` tool을 따른다. 프로세스 수만으로 저장·검수 성공을 판정하지 않는다.

## 기록 위치

- **설계 기록**은 `modeling/.almond/scene.sqlite3`에 둔다. 컨트롤러는 읽기 전용으로 조회한다. 제출 후 다음 회차를 열기 전의 초안은 해당 Hermes `logs/process-results/<proc_id>.json`에서 읽는다.
- **총괄 장부**는 `.orchestrate/state.json`이다. 건물별 `plan_id`·`rhino_file`·`version_no`·`expected_action`·`status`·`run_id`·`proc_id`·`agy_conversation_id`·`last_verify_log`·`last_pdf_path`와 `progress`를 원자적으로 갱신한다. `progress[].wrapper`에는 지시 요지, `progress[].cli`에는 해당 결과를 남긴다. 검토 대상은 식별자·경로·비교값으로 연결하고 본문을 복사하지 않는다. `last_pdf_path`는 같은 Plan의 마지막 제출 때만 갱신한다.
- 총괄 메모와 조사 결과는 `.orchestrate/YYYY/MM/DD/<session_id>/ledger.md`와 `chores/`에 둔다. 프로젝트 밖에 장부나 사본을 두지 않는다. `dispatch`의 일회용 OS Temp 프롬프트는 결과 확인 후 정리하며 `brief/`에 보관하지 않는다.
- **회차 산출물**은 `modeling/.almond/produced/<file_id>/.../<plan_id>/<NN>/`에 둔다. 루트는 PDF·요약, `brief/`는 작업자료, `Feedback/`은 사용자 마크업 수신 전용, `work/`는 중간물, `verify/`는 검증 증적이다. 구상·미바인딩 검증은 `.orchestrate/verify_fallback/`에 기록한다. 로그를 지우거나 미착수 폴더를 선점하지 않는다.

스킬 변경 후에는 [운영 자료 정렬 및 검증](README.md#변경-후-프로젝트-운영-자료-정렬-및-검증)을 따른다.
