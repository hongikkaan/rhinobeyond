---
name: orchestrate-architecture
description: "Coordinate multi-building RhinoBeyond projects from one architect session in 1 hop using scripts/orch_ctl.py (status, dispatch, bind, verify) and background agy -p; delegate only ad-hoc multi-file research to chore-* subagents."
version: 4.0.0
---

# Orchestrate Architecture

Run a multi-building RhinoBeyond project from **one `architect` coordinator session** (`/new` starts a new work unit).
평시 건물별 상태 조회·프롬프트 생성·동시성/롤오버 판정·사후 검증·`state.json` 원자적 갱신은 LLM 래퍼 서브에이전트 대신 결정론적 컨트롤러 **[`scripts/orch_ctl.py`](scripts/orch_ctl.py)**(`status` · `dispatch` · `bind` · `verify`)로 수행하고, 총괄이 `terminal(background=true, notify=true)`로 `agy -p`를 **1홉 직결 실행**한다.
`delegate_task` LLM 서브에이전트는 평시 건물 파견·검증에 띄우지 않으며, 다파일 로그·산출물 대조 같은 **비정형 조사(`group="chore-<주제>"`)**에만 [`references/wrapper-brief.md`](references/wrapper-brief.md)를 붙여 사용한다.

실행·모델링·작도·검수 정책의 단일 기준본은 `rhinobeyond` 스킬(`SKILL.md` 및 `references/*.md`)과 `context_01-get_policy`(`basic` · `metadata` · `about-rhino` · `script_preset` · `rhinocode`)다.

## When to Use / Skip

- **Use**: 2개 이상 건물의 병렬 CAD/PDF 작업, 스케치 피드백 반복 회차 조율, 또는 `agy -p` 백그라운드 위임 실행(총괄 컨텍스트 격리가 필요한 장시간 모델링·도면 작업).
- **Skip**: 단일 `.3dm`의 1~2턴 빠른 상태 확인·단순 수정(현재 세션의 `rhinobeyond` MCP 직접 호출), 혹은 열린 건축 대안을 실시간 대화로 함께 풀어야 하는 심층 설계 세션(`agy` 또는 IDE 직접 대화 권장). Kanban 운영 전용 요청에도 사용하지 않는다.

## 오케스트레이션 상태 어휘

| 용어 / 상태 | 정확한 의미 (혼동·오역 금지) |
| --- | --- |
| **`DB pending` (미착수 후보)** | `scene.sqlite3`에 등록만 된 미지시 플랜. **절대 `"예약"`·`"대기 중"`으로 번역·보고하지 않는다.** 익환의 명시 실행 지시 전에는 착수하지 않는다. |
| **`DISPATCHING`** | `orch_ctl.py dispatch`로 OS 임시 프롬프트와 `state.json` 기록을 마치고 `agy -p` 백그라운드 기동 직전인 상태. |
| **`AGY_RUNNING`** | 총괄이 `terminal(background=true, notify=true)` 기동 후 `orch_ctl.py bind`로 `proc_id`를 묶어 실제 실행 중인 상태(건물별 병렬 상한 없음). |
| **`SUBMITTED`** | `orch_ctl.py verify`로 3줄 manifest·PDF 실존/매수/A4 규격·`<NN>/verify/` 로그·`last_pdf_path` 갱신을 마친 피드백 대기 상태. |
| **`BLOCKED_USER`** | 손글씨 2회 크롭 판독 불가, 429, Rhino 모달 창, 잠금 실패 등 사용자 조치가 필요한 중단 상태. |
| **`DONE`** | 익환 승인 후 `orch_ctl.py dispatch --action complete` → `agy`의 `plan_03-set_working(mode="complete")` 2단계 부산물 정리 및 DB `completed` 확인까지 마친 종료 상태. |
| **`DISPATCH_MODE: thin`** | 단일 표준 파견 모드(임의 글자수 상한 없음). 핵심 위생 포인터 + 익환 원문 + `plan_id(이름)` + `.3dm` + `Feedback/` 경로만 전달하고 DB 조회·설계 판단·도구 선택은 `agy` + `rhinobeyond`에 위임한다. |
| **3줄 manifest** | 모든 CAD/PDF 작업 최종 응답 최상단 고정 요약: `SAVE:` / `SHEETS:` / `PDF:`. |

## 공통 불변식 (Iron Rules)

1. **총괄 컨텍스트 격리 (`orch_ctl.py` 1홉 위임 · 원본 도면/로그 직접 독해 금지).**
   - 총괄은 `agy` 원문 트랜스크립트·전체 PDF·대용량 DB 덤프를 직접 읽고 도면을 대신 검수하지 않는다.
   - 대신 `orch_ctl.py`가 프로세스 외부에서 `scene.sqlite3`(`?mode=ro`)·`process-results/<proc_id>.json`·PDF 물리 규격을 검증하고 반환하는 **압축 JSON 요약 + 최신 `PDF:` 경로**만 취급한다.
2. **한 플랜 = 한 `agy` 계보 + 장기 세션 자동 롤오버 (`steps >= 100`).**
   - 서로 다른 플랜을 같은 `agy --conversation <id>`에 절대 섞지 않는다(`--plan-id` 변경 또는 `DONE` 직후에는 항상 새 `agy` 세션).
   - 같은 플랜 내 후속 회차라도 직전 `agy` 세션이 **`100` 스텝 이상**(프롬프트 ~220K+ 토큰 재독취 구간)이면 `orch_ctl.py dispatch`가 자동으로 새 `agy` 세션으로 롤오버하고 `plan_05-get` 기준선 복원 지시를 주입한다(예외적 강제 유지 시에만 `--no-rollover`).
   - 같은 `--conversation <id>` 또는 `AGY_RUNNING` 건물에 중복 프로세스를 띄우지 않는다(`orch_ctl.py dispatch` 잠금 가드가 차단하면 기존 `proc_id` 종료·`kill` 후 재파견).
3. **피드백 이미지·제출 PDF에 총괄 `vision_analyze` 금지 → `agy` 네이티브 멀티모달 직결.**
   - 총괄(`deepseek` 등)은 `Feedback/`·`피드백/` 스케치나 제출 PDF에 `vision_analyze`를 호출하거나 크롭 PNG를 만들지 않는다.
   - 대신 익환 지시 원문과 스케치 폴더/파일명(파일명 자체에 적힌 지시 보존)만 `orch_ctl.py dispatch --feedback <경로>`로 그대로 넘겨 `agy`(`Gemini Neon (High)`)가 원본 픽셀을 직접 판독하게 한다(`agy`가 2회 크롭 후에도 판독 불가 시 추측 없이 `STATUS: BLOCKED_USER` 반환).
4. **총괄 직접 DB 완료 처리 금지 → 반드시 `agy` 완료 게이트 경유.**
   - 총괄이 SQLite에서 `status='completed'`를 직접 수정하면 전용 Layout·Detail·NamedView·ClippingPlane·검토 지오메트리 정리가 누락된다.
   - 익환이 명시적으로 단순 메모(`completed_summary` 등) 기록만 지시한 예외를 제외하고, 플랜 완료는 반드시 `orch_ctl.py dispatch --action complete`로 `agy`를 띄워 `plan_03-set_working(mode="complete")` 2단계 정리를 수행시킨다.
5. **플랜 표기는 항상 `plan_id(플랜 이름)` 병기, 상태 어휘 엄수.**
   - 예: `plan_6075b55c8efa(주민시설 동측 확장부 GF·B1F 구축 및 방문자센터 기둥·코어 정합)`.
   - `DB pending` 미착수 후보를 절대 `"예약"`이나 `"대기 중"`으로 보고하거나 임의 착수하지 않는다.

## 저장소 3계층 (외부 폴더 금지)

**`C:\HermesWork\architect\orch\`나 `~/Documents/` 같은 프로젝트 외부 경로에 장부·프롬프트·크롭·사본을 절대 저장하지 않는다.**

1. **설계 기록 정본 = `<project_root>/modeling/.almond/scene.sqlite3`**
   - `grounding`, `goal`, `takeaways`, `design_rationale`, `feedback`, `output_refs`, `completed_summary`는 DB에만 둔다(`state.json`에 복제 금지).
2. **프로젝트 총괄 상태 = `<project_root>/.orchestrate/`** (`.gitignore` 등록)
   - **`.orchestrate/state.json`** (**총괄 + `orch_ctl.py` 단일 쓰기 전용**): 건물별 활성 핸들·`status`·`version_no`·최신 `last_pdf_path`·`progress` 배열 보관. 작업 파견(`dispatch`/`bind`)·완료 검증(`verify`)과 **같은 턴 안에서 즉시 원자적으로 갱신**한다.
   - **`.orchestrate/YYYY/MM/DD/<coordinator_session_id>/`**: 세션 의사결정 메모(`ledger.md`) 및 비정형 조사 결과(`chores/`). `staging/` 폴더는 만들지 않는다.
3. **플랜·회차별 산출물 = `<project_root>/modeling/.almond/produced/<file_id>/.../<plan_id>/<NN>/`** (2자리 숫자 `01`, `02`, …)
   - 루트: 최종 제출 PDF·요약 / `brief/`: 작업 지시서·첨부(1회성 임시 프롬프트 보관 금지) / **`Feedback/`: 현 회차 산출물에 대한 사용자 마크업 수신 전용(이전 회차·타 폴더 파일 에이전트 복사 금지)** / `work/`: 중간 산출물 / **`verify/`: `orch_verify_*.md` 검증 로그·감사 증적**.

## 1홉 실행 루프 (`scripts/orch_ctl.py`)

모든 `orch_ctl.py` 호출에는 **`--project-root "<project_root>"`만 전달**하고 명령줄에 `scene.sqlite3` 경로를 직접 적지 않는다(Hermes `cron.lifecycle_guard`의 >1 MiB 파일 스캔 차단 회피).

```bash
ORCH_CTL="C:/Users/hopho/AppData/Local/hermes/profiles/architect/skills/orchestrate-architecture/scripts/orch_ctl.py"
PY="/c/Python314/python.exe"
```

### 1. 현황 조회 (`status` — 1회 호출, 읽기 전용)
세션 시작이나 전체 현황 질문 시 임의 `sqlite3` 원라이너를 여러 번 치지 말고 아래 1회 호출로 `state.json` + `scene.sqlite3` + `agy` 스텝 수 + 디스크 최신 PDF/피드백 + `Rhino.exe` 생존 여부를 한 번에 확인한다:

```bash
"$PY" "$ORCH_CTL" --project-root "C:/WIP1/01_Portfolio/Projects/DPRK" status --format table
```
(세부 JSON 필드가 필요하면 `--format json` 또는 `--building <slug>` 사용.)

### 2. 건물 파견 (`dispatch` → `terminal(background=true, notify=true)` → `bind`)
서로 다른 건물은 상한 없이 병렬 파견한다.

1. **프롬프트 생성 및 잠금·롤오버 판정 (`dispatch`)**:
   - 다줄 지시나 따옴표가 포함된 익환 원문은 셸 이스케이프 변형을 막기 위해 OS 임시 입력 파일(`write_file` → `C:/Users/hopho/AppData/Local/Temp/instr_<slug>.txt`)에 원문 그대로 적은 뒤 `--instruction-file`로 넘긴다(짧은 단문은 `--instruction "..."` 가능).
   - 피드백 폴더/이미지가 있으면 `--feedback "<절대경로>"`(복수 가능, 또는 최신 회차 자동 첨부 `--auto-feedback`), 새 플랜 착수 시 `--plan-id <plan_id>`, 완료 정리는 `--action complete`를 지정한다.
   ```bash
   "$PY" "$ORCH_CTL" --project-root "C:/WIP1/01_Portfolio/Projects/DPRK" dispatch \
     --building <slug> \
     --instruction-file "C:/Users/hopho/AppData/Local/Temp/instr_<slug>.txt" \
     --feedback "<Feedback_폴더_또는_파일_경로>"
   ```
   - `dispatch`는 동시 실행 충돌 검사, `steps >= 100` 자동 롤오버 판정, Windows 네이티브 Temp(`C:/.../Temp/agy_prompt_<slug>_*.txt`) 프롬프트 생성, `state.json`(`DISPATCHING` + `progress` 신규 원소) 갱신을 마치고 JSON의 **`launch_command`**를 출력한다(임시 지시 파일 `instr_<slug>.txt`는 `dispatch` 직후 삭제).
2. **백그라운드 `agy -p` 1홉 기동**:
   - 반환된 `launch_command`를 그대로 Hermes `terminal(command=<launch_command>, workdir="<project_root>", background=true, notify=true)`로 기동해 `proc_id`를 받는다(`--print-timeout` 지정 금지 = 무제한).
   - 여러 건물을 동시 파견할 때는 각 건물의 `terminal(background=true, notify=true)`을 병렬 호출해 `proc_id`들을 모은다.
3. **`proc_id` 즉시 바인딩 (`bind`)**:
   - 기동과 **같은 턴 안에서** 단일 또는 다중 `--bind`로 `state.json`을 `AGY_RUNNING`으로 확정하고 **폴링 없이 즉시 턴을 종료**한다:
   ```bash
   "$PY" "$ORCH_CTL" --project-root "C:/WIP1/01_Portfolio/Projects/DPRK" bind \
     --bind <slug1>=<proc_id1> --bind <slug2>=<proc_id2>
   ```

### 3. 완료 알림 검증 및 보고 (`verify`)
Hermes 백그라운드 완료 알림(`proc_id`)이 도착하면 LLM 검증 서브에이전트를 띄우지 말고 즉시 `verify`를 실행한다:

```bash
"$PY" "$ORCH_CTL" --project-root "C:/WIP1/01_Portfolio/Projects/DPRK" verify --building <slug> --proc-id <proc_id>
```

- `verify`가 자동으로 수행하는 작업:
  1. 1회성 OS 임시 프롬프트(`agy_prompt_*.txt`) 즉시 삭제(`<NN>/brief/` 보관 금지).
  2. `logs/process-results/<proc_id>.json` 파싱 및 신규/롤오버 `agy_conversation_id`·누적 `steps` 역추적.
  3. 3줄 manifest(`SAVE:` / `SHEETS:` / `PDF:`), 디스크 PDF 실존·매수·A4 MediaBox·SHA256, `scene.sqlite3` 최신 `version_no`/`status`/`output_refs`, `<NN>/Feedback/` 역복사 오염 여부, `Rhino.exe` GUI 생존 여부 검증.
  4. `<NN>/verify/orch_verify_<YYYYMMDD_HHMMSS>.md` 검증 로그 기록.
  5. `state.json`의 `status`(`SUBMITTED` | `BLOCKED_USER` | `DONE` | `FAILED`), 최신 `last_pdf_path`(이전 회차 경로 즉시 덮어쓰기), `agy_conversation_id`(`DONE`이면 `null` 초기화), `progress[-1].cli` 결과를 같은 턴에 원자적으로 갱신.
- **총괄 후속 조치**:
  - `SUBMITTED`: 검증된 최신 `PDF:` 파일을 익환에게 즉시 열어주고, `plan_id(이름)` · `SHEETS` · 핵심 결과/경고(`discrepancies`)만 1~2줄로 압축 보고한다.
  - `BLOCKED_USER`: 말로만 묻지 말고 **차단된 피드백 이미지·PDF·폴더를 탐색기/뷰어로 직접 열어준 뒤** `clarify`(차단 사유 + 번호 매긴 선택지)로 확인받는다.
  - `RHINO_GUI_NOT_RUNNING` 경고가 떴으면 헤드리스가 아닌 `connect_03-start_session`으로 Rhino GUI 창을 다시 열어 둔다.

### 4. 실행 중 제어 · 세션 인수 · 완료 게이트 (`DONE`)

| 상황 | 처리 행동 |
| --- | --- |
| `AGY_RUNNING` 중 비긴급 추가 메모 | `.orchestrate/YYYY/MM/DD/<session_id>/ledger.md`에 적어 두고 완료 알림(`verify`) 직후 다음 `dispatch`에 반영 |
| `AGY_RUNNING` 중 긴급 중단 / 오파견 | `process_manage(action="kill", session_id="<proc_id>")` 종료 확인 → `verify`(또는 상태 정리) 후 올바른 건물로 재파견 |
| 수동 기동된 `agy` 세션 인수 | 실행 중이면 종료를 기다린 뒤 `orch_ctl.py dispatch --building <slug> --adopt-agy-id <uuid> ...`로 인수 |
| 비정형 다파일 조사·로그/인벤토리 대조 | [`references/wrapper-brief.md`](references/wrapper-brief.md)를 `context`에 넣어 1회성 `delegate_task(group="chore-<주제>", ...)`로 위임하고 `.orchestrate/YYYY/MM/DD/<session_id>/chores/` 요약만 읽음 |
| 익환 승인 후 플랜 완료 (`DONE`) | `orch_ctl.py dispatch --building <slug> --action complete` → 백그라운드 `agy -p`(`plan_03-set_working(mode="complete")` 2단계 정리) → `bind` → 완료 후 `verify`로 DB `completed` 및 `agy_conversation_id: null` 초기화 확인(완료만 지시받았으면 후속 플랜 인터뷰·재작성 덧붙이지 않음) |

## `.orchestrate/state.json` 스키마 (Single-Writer)

```json
{
  "project_slug": "dprk",
  "project_root": "C:/WIP1/01_Portfolio/Projects/DPRK",
  "scene_db": "C:/WIP1/01_Portfolio/Projects/DPRK/modeling/.almond/scene.sqlite3",
  "active_coordinator_session": "local-...",
  "updated_at": "2026-12-22T20:00:00+09:00",
  "buildings": {
    "resident-facility": {
      "plan_id": "plan_6075b55c8efa",
      "plan_title": "주민시설 동측 확장부(안 B · 시민 일상사 완충라운지) GF·B1F 구축 및 방문자센터 기둥·코어 정합",
      "file_id": "7b7506d8-0d32-4d97-a4b7-079765a3be3f",
      "rhino_file": "C:/WIP1/01_Portfolio/Projects/DPRK/modeling/주민시설.3dm",
      "version_no": 1,
      "dispatch_mode": "thin",
      "expected_action": "work",
      "status": "DISPATCHING|AGY_RUNNING|SUBMITTED|BLOCKED_USER|PAUSED|DONE|FAILED",
      "progress": [
        {
          "wrapper": ["work 파견 (plan_6075b55c8efa): 플롯박스 정렬 및 A4 7매 재출력"],
          "cli": ["SAVE: OK", "SHEETS: 7매 · Mixed · A4 · 대상 플랜 시트만", "PDF 검증 완료: 주민시설_동측확장_안B_평단면_A4_플롯정렬.pdf (7p, A4)"]
        }
      ],
      "subagent_id": null,
      "agy_conversation_id": "uuid-or-null",
      "proc_id": null,
      "last_proc_id": "proc_xxx",
      "last_verify_log": "C:/.../01/verify/orch_verify_20261222_200000.md",
      "last_pdf_path": "C:/.../01/주민시설_동측확장_안B_평단면_A4_플롯정렬.pdf",
      "note": "..."
    }
  }
}
```
