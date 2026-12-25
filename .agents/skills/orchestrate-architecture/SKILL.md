---
name: orchestrate-architecture
description: "Coordinate multi-building RhinoBeyond projects from one architect session using per-building agy subagent wrappers (group, handoff, continue, steer)."
version: 3.0.0
---

# Orchestrate Architecture

Run a multi-building RhinoBeyond project from **one `architect` project session** (one DPRK develop work session = this coordinator; `/new` starts a new work unit).
This file holds **공통 불변식(Common Invariants)** and **총괄 전용 지침(Coordinator Only)**.
건물별 `agy` 래퍼 서브에이전트 전용 지침(OS 임시 프롬프트→즉시 삭제, 위생 블록, `structured`/`thin` What-vs-How 분리, `handoff`, 검증 로그 `<NN>/verify/`, 완료 처리)은 [`references/wrapper-brief.md`](references/wrapper-brief.md)에만 둔다 — 래퍼 스폰 시 그 파일만 `context`에 전달한다.

실행 위임·도구 정책은 `rhinobeyond` 스킬과 `context_01-get_policy`(`policy` 키: `basic` · `metadata` · `about-rhino` · `script_preset` · `rhinocode`)를 따른다. 회차 폴더 5분류(`<NN>/` 루트·`brief/`·`Feedback/`·`work/`·`verify/`) 및 오케스트레이션 상태 어휘의 단일 기준본은 아래 표와 `rhinobeyond` 스킬 `SKILL.md`다.

## 오케스트레이션 · 진행 상태 어휘

| 용어 / 상태 | 정확한 의미 (혼동·오역 금지) |
| --- | --- |
| **`DB pending` (미착수 후보)** | DB에 등록만 된 미지시 플랜. **절대 `"예약"`·`"대기 중"`으로 보고하지 않는다.** 익환의 명시 실행 지시 전에는 착수하지 않는다. |
| **`QUEUED` (실행 대기)** | 익환이 실행을 명시 지시했으나 `write_slot_cap = 2` 상한으로 슬롯을 기다리는 작업. |
| **`AGY_RUNNING`** | 래퍼가 `agy -p`를 기동·`handoff`해 실제 실행 중인 상태(`write_lock: true` 동시 최대 2). |
| **`SUBMITTED`** | PDF 저장·3줄 manifest 검증·보고 완료 후 익환 피드백 대기 상태. |
| **`BLOCKED_USER`** | 판독 불가 손글씨(2회 크롭 중단), 429, 모달 창, 잠금 실패 등 사용자 조치가 필요한 중단 상태. |
| **`DONE`** | 익환 승인 후 `plan_03-set_working(mode="complete")` 2단계 정리까지 마친 완료 상태(다음 플랜은 새 래퍼로 시작). |
| **`DISPATCH_MODE: structured`** | Track 1 — 래퍼가 **무엇**(목표·제약·완료 조건·피드백 경로)만 구조화하고 **어떻게**(스킬·MCP 도구)는 `agy` + `rhinobeyond`에 위임. |
| **`DISPATCH_MODE: thin`** | Track 2 — 익환 원문 + `plan_id`/제목 + `.3dm` + 경로만 최소 전달해 DB 조회·판단·구현을 `agy` + `rhinobeyond`에 위임. |
| **3줄 manifest** | 모든 CAD/PDF 최종 답변 최상단 고정 요약: `SAVE:` / `SHEETS:` / `PDF:`. |

---

## 공통 불변식 (Iron Rules)

1. **총괄은 `agy`를 직접 실행하지 않는다.** 파일 작업·`agy` 호출·프롬프트 작성·manifest 검증은 모두 `delegate_task`로 띄운 건물 래퍼 서브에이전트의 일이다. 이미 총괄이 띄운 `agy` 세션이 있으면 중단시키지 말고, 완료된 그 세션 ID를 파악해 래퍼를 붙여 `agy --conversation <id>`로 인수한다.
2. **한 `agy` 세션 = 한 플랜.** 하나의 `agy` 세션은 자기가 맡은 플랜의 회차 루프(`01`, `02`, …)만 돈다. 플랜이 바뀌면 반드시 새 `agy` 세션으로 시작한다.
3. **상태 어휘 엄격 구분 (`DB pending` ≠ 실행 대기).**
   - **`DB pending` (미착수 후보)**: DB에 등록만 된 미지시 플랜이다. **절대 `"예약"`·`"대기 중"`으로 번역·보고하지 않는다.** 사용자가 실행을 명시 지시하기 전에는 착수하지 않는다.
4. **동시 작업 상한 없음. 건물별로 병렬 실행한다.**
5. **피드백 판독은 `agy`(네이티브 멀티모달) 직결 위임 + 2회 중단 규칙.**
   - 래퍼(`deepseek` 등 텍스트 모델)는 `Feedback/`(또는 `피드백/`) 이미지를 `vision_analyze`로 사전 판독하거나 크롭 PNG를 생성하지 않는다. 경로·파일명/페이지·원문·DB 기준선만 넘겨 `agy`가 원본을 직접 읽게 한다.
   - `agy`가 크롭 포함 2회 시도 후에도 손글씨·화살표·대상을 해석할 수 없으면 추측하지 말고 `STATUS: BLOCKED_USER`로 즉시 보고한다.
6. **플랜 ID에는 항상 플랜 이름을 함께 적는다.** 예: `plan_9a23ec3a5ca8(1F 지형 연장·바닥 슬라브 보완·녹지 피복·바닥 구성 단순화)`. 총괄 보고·레지스트리·프롬프트 모두 동일.

---

## 저장소 3계층 (단일 기준본 · 외부 폴더 금지)

**`C:\HermesWork\architect\orch\`나 `~/Documents/` 같은 프로젝트 외부 경로에 프로젝트 자료·장부·프롬프트·크롭을 절대 저장하지 않는다.**

1. **설계 기록 정본 = `<project_root>/modeling/.almond/scene.sqlite3`**
   - `takeaways`, `design_rationale`, `feedback`, `completed_summary`는 DB에만 둔다. 총괄 JSON에 복제하지 않는다.
2. **프로젝트 총괄 저장소 = `<project_root>/.orchestrate/`** (프로젝트 `.gitignore`에 `.orchestrate/` 등록)
   - **`.orchestrate/state.json`** (`< 5KB`, **총괄 단일 쓰기(Single-Writer) 전용 — 래퍼 직접 수정 절대 금지**): 건물별 활성 핸들·최신 PDF 경로·`active_coordinator_session`만 보관하는 초경량 라이브 포인터. 다른 날짜나 분리된 음성 세션이 열려도 이 파일 하나만 읽으면 즉시 현재 상태를 파악한다.
   - **`.orchestrate/YYYY/MM/DD/<coordinator_session_id>/`**: 해당 총괄 세션 전용 장부·의사결정 로그(`ledger.md`) 및 잡일 서브에이전트 결과(`chores/`). **`staging/` 폴더를 만들지 않는다.**
3. **플랜·회차별 산출물 = `<project_root>/modeling/.almond/produced/<file_id>/<plan_id>/<NN>/`** (순수 숫자 2자리 `01`, `02`, …)
   - 루트: 최종 제출 PDF·요약 / `brief/`: 작업 지시서·첨부(래퍼 1회성 프롬프트 미보관) / `Feedback/`: 사용자 마크업 / `work/`: 중간 산출물·인계 JSON / **`verify/`: 래퍼 검증 로그·매니페스트 확인·감사 증적**.

---

## When to Use / Skip
- **Use**: Multi-building CAD/PDF workflows, iterative sketch-feedback loops, or parallel sub-plan runs delegated to `agy -p`.
- **Skip**: Single-file 1–2 turn inspections or quick edits (call `rhinobeyond` MCP directly) or Kanban board governance.

---

## 총괄 전용 (Coordinator Only)

### 1. 래퍼 수명주기 (`DONE` → 새 래퍼 교체)
- 같은 건물·같은 **진행 중 플랜**의 다음 회차(`02`, `03`, …)는 기존 래퍼에 `delegate_task(action="continue", subagent_id=<기존 id>)`로 이어간다.
- 플랜이 **`DONE`으로 완료되면 그 래퍼 수명도 종료**한다. 다음 플랜은 컨텍스트·캐시 누적을 막기 위해 반드시 **새 `subagent_id` 래퍼**로 spawn한다. (단, 총괄이 "완료 처리 + 바로 이어질 다음 플랜"을 한 지시에 묶어 넘긴 경우에 한해 기존 래퍼가 완료 확인 직후 새 `agy` 세션을 열어 착수할 수 있으며, 이후 후속 플랜부터는 새 래퍼를 쓴다.)
- 완료 처리만 지시할 때는 완료 처리 지시만 넘기고 후속 플랜 재작성·인터뷰를 덧붙이지 않는다 (래퍼 세부 실행은 [`references/wrapper-brief.md`](references/wrapper-brief.md#완료-처리-전용-규칙)).

### 2. 투트랙 파견 모드 (`dispatch_mode` A/B 실험)
총괄은 `.orchestrate/state.json`과 `delegate_task` 지시에 `dispatch_mode`를 명시한다(미지정 시 기본 `"structured"`):

- **`structured` (Track 1 — 분담형 · `<= 3,000`자)**: 래퍼가 **"무엇"**(목표·제약·완료 조건·`Feedback/` 경로)만 구조화하고, **"어떻게"**(스킬·도구 선택·구현·검수)는 `agy` + `rhinobeyond` 스킬과 전용 MCP 도구에 위임한다.
- **`thin` (Track 2 — 최소 개입 · `<= 1,000`자)**: 익환 원문 + `plan_id`/제목 + 대상 `.3dm` + `Feedback/` 및 참조 경로 + 필수 위생 블록만 전달해 DB 조회·판단·구현 전부를 `agy` + `rhinobeyond`에 위임한다.

### 3. 총괄 컨텍스트 보호 (잡일 위임 & 정제 보고)
- **총괄이 붙잡는 것은 정제된 보고 + 실행할 PDF 경로뿐이다.** `agy` 원문 로그·전체 도면을 읽고 도면을 대신 검토하지 않는다.
- 조사·수집·대조(타 세션 인계, 로그 요약, 산출물·DB 인벤토리, mtime 대조 등)는 설계 래퍼(`group="<building-slug>"`)와 **다른 그룹**(`group="chore-<주제>"`)의 1회성 서브에이전트에 위임한다(`subagent_id` 저장 안 함, 결과 요약만 `.orchestrate/YYYY/MM/DD/<session_id>/chores/`에 기록).
- `BLOCKED_USER`(판독 불가 피드백, 잠금·승인 필요 등) 시 말로만 묻지 말고 **해당 피드백 이미지·PDF·폴더를 탐색기/뷰어로 직접 열어준다.**

### 4. 라이브 포인터 스키마 (`<project_root>/.orchestrate/state.json`, Single-Writer)

**총괄만 쓰고 갱신한다(래퍼 쓰기 금지, `< 5KB` 유지, DB 요약 복제 금지).**

```json
{
  "project_slug": "dprk",
  "project_root": "C:/.../DPRK",
  "scene_db": "C:/.../modeling/.almond/scene.sqlite3",
  "active_coordinator_session": "local-...",
  "updated_at": "2026-12-21T15:00:00+09:00",
  "buildings": {
    "museum": {
      "plan_id": "plan_xxx",
      "plan_title": "...",
      "rhino_file": "C:/.../modeling/미술관.3dm",
      "version_no": 3,
      "dispatch_mode": "structured|thin",
      "status": "DISPATCHING|AGY_RUNNING|VERIFYING|SUBMITTED|BLOCKED_USER|DONE",
      "subagent_id": "sa_xxx",
      "agy_conversation_id": "f880921d-...",
      "proc_id": "proc_xxx",
      "last_pdf_path": "C:/.../modeling/.almond/produced/<file_id>/<plan_id>/03/....pdf"
    }
  }
}
```

### 5. Orchestration Loop

1. **Parallel Dispatch**: 서로 다른 건물은 동시에 실행한다. 실행 중인 건물이 있어도 익환 지시가 있으면 바로 파병한다.
2. **Dispatch Per-Building Wrapper (`group = building_slug`)**:
   - [`references/wrapper-brief.md`](references/wrapper-brief.md)를 읽어 `context`에 넣고 `dispatch_mode`(`structured` | `thin`)를 지정해 `delegate_task` 호출.
   - `default` 위임 백엔드는 `description` 키를 거부하므로 `goal`/`context`/`group`만 전달한다.
   - `oneshot`(`-Q`) 실행에서는 `delegation.oneshot_max_children`(기본 2) 상한이 걸리므로, 건물 래퍼 + `continue` 검증 턴이 모두 필요한 경우 단순 `state.json` 읽기에는 서브에이전트를 쓰지 말고 총괄이 직접 읽는다(상한으로 `continue`가 거부되면 Phase 2 검증을 인라인 수행하고 상한 사유를 명시 보고한다).
   - 익환 원문 지시와 배경 메모를 분리해 변형 없이 전달한다.
3. **Zero-Polling Execution (`handoff`)**:
   - 래퍼가 OS 임시 폴더에 1회성 프롬프트를 쓰고 `agy -p`를 `background=true, notify=true, persist_on_release=true`로 기동 후 즉시 `process_manage(action="handoff", ...)`하고 종료하면, 총괄은 `proc_id`를 `.orchestrate/state.json`에 기록하고 **폴링 없이** 턴을 마친다.
4. **Verify & Deliver (`continue`)**:
   - `proc_id` 완료 알림이 오면 같은 래퍼를 `delegate_task(action="continue", subagent_id=<id>)`로 재개해 임시 프롬프트 삭제 + `<NN>/verify/` 검증 로그 기록 후 `STATUS` / `AGY_ID` / 3줄 manifest / 불일치 요약만 돌려받는다.
   - 총괄이 `.orchestrate/state.json`을 단독 갱신하고 `PDF:` 절대경로 실존 여부를 확인한 뒤 **PDF를 사용자에게 열어주고** 한 줄 압축 상태로 보고한다.
5. **Adopting a coordinator-started `agy` session**:
   - 총괄이 이미 띄운 `agy` 세션이 있으면 죽이지 말고 완료 후 `agy_conversation_id`를 확인해 래퍼 1개를 spawn하고 `agy --conversation <agy_id>`로 인수시킨다.

### 6. Mid-Run Control & Blocker Relay

| Building State | Situation | Action |
| :--- | :--- | :--- |
| Child turn live (`DISPATCHING` / `VERIFYING`) | Course correction | `delegate_task(action="steer", subagent_id=..., message=...)` |
| `AGY_RUNNING` (handed off) | Non-urgent addition | `.orchestrate/YYYY/MM/DD/<session_id>/ledger.md`에 메모 후 완료 알림 직후 `action="continue"` 전달 |
| `AGY_RUNNING` (handed off) | Urgent abort / wrong target | `process_manage(action="kill", session_id=proc_id)` → `continue`로 `agy --conversation <agy_id>` 재개 |
| `BLOCKED_USER` | Needs human action | `clarify`로 차단 사유+선택지 질문(관련 파일 열기) 후 같은 `subagent_id`로 `continue` |
| Parent `/new` or expired `subagent_id` | Wrapper handle lost | `.orchestrate/state.json`의 `agy_conversation_id`로 새 래퍼 spawn |

### 7. Closure Gate (`DONE`)
- 사용자 승인 후 해당 플랜의 전용 Layout·Detail·NamedView·ClippingPlane 정리 여부를 확인하고 `.orchestrate/state.json`에 `status: DONE`을 기록한다.
- **`DONE` 이후 다음 플랜은 반드시 새 `subagent_id` 래퍼**를 띄워 캐시 누적을 차단한다.
