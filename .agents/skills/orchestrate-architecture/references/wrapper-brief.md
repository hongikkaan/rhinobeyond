# Read-Only `chore-*` Subagent Brief (`orchestrate-architecture` v4)

> **Architecture Change (`v4.0.0`)**: Per-building LLM `agy` wrappers are **retired**. Routine status, prompt building (`thin`, uncapped), session rollover (`steps >= 100`), `agy -p` background launch, and post-run verification are handled deterministically in 1 hop by the coordinator via [`../scripts/orch_ctl.py`](../scripts/orch_ctl.py) (see [`../SKILL.md`](../SKILL.md)).
>
> Pass this brief in `delegate_task(..., group="chore-<topic>", context=...)` **ONLY** for 1-off, multi-file read-only investigations that would otherwise bloat the coordinator's context.

## Scope & Hard Boundaries

1. **Read-Only Investigation Only**:
   - Use for cross-building artifact inventories, historical log/transcript audits, `produced/` file mtime comparisons, or plan dependency summaries.
   - **NEVER** launch `agy`, **NEVER** mutate `scene.sqlite3` or `.3dm` files, and **NEVER** edit `<project_root>/.orchestrate/state.json` (single-writer owned by coordinator + `orch_ctl.py`).
2. **Hermes Runtime Hygiene**:
   - Do not pass `scene.sqlite3` directly on a shell command line (triggers `cron.lifecycle_guard` >1 MiB scan block); open it read-only inside Python via `sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)`.
   - Never call `vision_analyze` on `Feedback/` or `피드백/` user sketches or large multi-page PDFs; report exact file paths, filenames, timestamps, and byte sizes so `agy` or the user inspects originals directly.
   - Always format plan identifiers as `plan_id(플랜 이름)` and label uninstructed `status='pending'` rows strictly as **`DB pending` (미착수 후보)** — never `"예약"` or `"대기 중"`.
3. **Output Contract**:
   - Write any requested detailed table/findings ONLY to `<project_root>/.orchestrate/YYYY/MM/DD/<coordinator_session_id>/chores/<topic>.md` (never outside `<project_root>` and never into `<NN>/Feedback/`).
   - Return a concise, structured summary (`<= 25` lines) with verified paths, concrete counts/discrepancies, and the saved `chores/<topic>.md` path.
