"""Exercise the controller with disposable projects, agy processes and legacy replies."""
from contextlib import closing
import importlib.util
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / ".agents/skills/orchestrate-architecture/scripts/orch_ctl.py"
spec = importlib.util.spec_from_file_location("orch_ctl", SCRIPT)
ctl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctl)
ORIGINAL = "X3 기둥 변경을 반영하고 폐관 후 통과와 거주 경계도 검토해 바로 실행해."
REVIEW = "브릿지는 유지하고 X3 접합부를 단면으로 입증한다."
OBSERVATION = "북측 접근은 가능하나 단차가 있다. 단면에서 폐관 경계를 검증한다."
DRAFT = dict(grounding="V1의 접근 단차", goal="폐관 후 통과 검증", input_refs=["U8.pdf"], feedback="미술관 연결")


def test_installed_controller_loads_sibling_from_unrelated_cwd(tmp_path):
    scripts = tmp_path / "installed" / "scripts"
    scripts.mkdir(parents=True)
    for source in (SCRIPT, SCRIPT.with_name("orch_review.py")):
        (scripts / source.name).write_bytes(source.read_bytes())
    cwd = tmp_path / "unrelated"
    cwd.mkdir()
    (cwd / "orch_review.py").write_text("raise AssertionError('wrong module')", encoding="utf8")
    python = [sys.executable, "-E", "-s", "-B", "-X", "utf8"]
    controller = str(scripts / SCRIPT.name)
    direct = """import importlib.util, sys
spec = importlib.util.spec_from_file_location("installed_ctl", sys.argv[1])
ctl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctl)
ctl.main(["--help"])
"""
    for arguments in ([controller, "--help"], ["-c", direct, controller]):
        result = subprocess.run(python + arguments, cwd=cwd, capture_output=True, encoding="utf8", check=True)
        assert "dispatch" in result.stdout and "verify" in result.stdout


@pytest.mark.parametrize("current_exists", [False, True])
def test_previous_storage_requires_review_before_dispatch(tmp_path, current_exists):
    modeling = tmp_path / "modeling"
    previous = modeling / ".almond"
    previous.mkdir(parents=True)
    current = modeling / ".rhinobeyond"
    if current_exists:
        current.mkdir()
    with pytest.raises(OSError, match="Previous project storage"):
        ctl._resolve_scene_db(tmp_path, {})
    assert current.exists() == current_exists
    assert not list(previous.iterdir())


class Project:
    def __init__(self, root, capture):
        self.root, self.capture = root, capture
        self.model = root / "modeling/museum.3dm"
        self.db = self.model.parent / ".rhinobeyond/scene.sqlite3"
        self.folder = self.db.parent / "produced/file/parent/p"
        self.state = root / ".orchestrate/state.json"
        self.results = root / "hermes/logs/process-results"
        self.agy = root / "agy/conversations"
        for directory in (self.db.parent, self.state.parent, self.results, self.agy):
            directory.mkdir(parents=True)
        self.model.touch()
        self.write_state(dict(plan_id="p", rhino_file=self.model.as_posix(), file_id="file", status="PAUSED"))
        self.sql("""
            CREATE TABLE generation_plans(plan_id PRIMARY KEY, title, version_no, artifact_dir, completed_summary, updated_at);
            CREATE TABLE plan_versions(plan_id, version_no, grounding, goal, feedback, takeaways, design_rationale,
                                       status, artifact_dir, input_refs_json, output_refs_json, updated_at);
            CREATE TABLE generation_plan_files(plan_id, file_name);
            INSERT INTO generation_plans VALUES('p','미술관',1,'','',''), ('q','지하',1,'','','');
            INSERT INTO generation_plan_files VALUES('p','museum.3dm'),('q','museum.3dm');
            INSERT INTO plan_versions VALUES('p',1,'X3 기둥','통과','','','','pending','','["U8.pdf"]','[]',''),
                                            ('q',1,'지하','단차','','','','pending','','["U8.pdf"]','[]','');
        """)
        self.options = ["--project-root", str(root), "--agy-home", str(self.agy.parent),
                        "--hermes-home", str(root / "hermes")]
        self.owner = self.call("claim", "--session", "hermes:original")["owner"]
        self.options.extend(["--owner", self.owner])

    def sql(self, script):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.executescript(script)

    def building(self):
        return json.loads(self.state.read_text("utf-8"))["buildings"]["museum"]

    def write_state(self, building):
        state = json.loads(self.state.read_text("utf-8")) if self.state.exists() else {}
        state["buildings"] = {"museum": building}
        self.state.write_text(json.dumps(state), "utf-8")

    def call(self, *args, code=0):
        result = ctl.main([*self.options, *args])
        out, err = self.capture.readouterr()
        assert result == code, (args, out, err)
        return json.loads(out) if out else err

    def dispatch(self, *args, code=0, instruction=ORIGINAL):
        return self.call("dispatch", "--building", "museum", "--instruction", instruction, *args, code=code)

    def execute(self, run, *args, **kw):
        return self.dispatch("--action", "execute", "--reviewed-run", run, "--review-note", REVIEW, *args, **kw)

    def status(self):
        return self.call("status", "--building", "museum", "--format", "json")["buildings"]["museum"]

    def result_path(self, proc):
        return self.state.parent / "runs" / proc / "result.json"

    def finish(self, output, code=0, proc=None, exit_code=0):
        b = self.building()
        proc = proc or b["proc_id"]
        data = dict(id=proc, output=output, exit_code=exit_code)
        if b.get("result_source") == "project":
            data.update(run_id=b["run_id"], building="museum", runner_pid=111, worker_pid=222,
                        started_at=b["dispatched_epoch"], finished_at=b["dispatched_epoch"])
            self.result_path(proc).write_text(json.dumps(data), "utf-8")
        else:
            (self.results / f"{proc}.json").write_text(json.dumps(data), "utf-8")
        return self.call("verify", "--building", "museum", "--proc-id", proc, code=code)

    def ready(self, run, draft=None):
        text = OBSERVATION + "\n"
        if draft:
            text += "NEXT_PLAN: " + json.dumps(draft, ensure_ascii=False) + "\n"
        return self.finish(text + f"PLAN_READY: {run['run_id']}")

    def session(self, steps, *, large=False, payload=b""):
        db = self.agy / "session.db"
        with closing(sqlite3.connect(db)) as conn:
            if steps is not None:
                conn.execute("CREATE TABLE steps(idx, step_payload)")
                conn.executemany("INSERT INTO steps VALUES(?,?)", ((i, payload) for i in range(steps)))
                conn.commit()
        if large:
            with db.open("ab") as f:
                f.truncate(14 * 1024 * 1024)
        self.write_state(self.building() | {"agy_conversation_id": "session"})

    def open_second(self):
        self.sql("""UPDATE generation_plans SET version_no=2 WHERE plan_id='p';
                    INSERT INTO plan_versions VALUES('p',2,'V1의 접근 단차','폐관 후 통과 검증','','','',
                                                     'running','','["U8.pdf"]','[]','');""")

    def pdf(self, version=1, *, media=b"595 842"):
        path = self.folder / f"{version:02}" / "study.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.4\n1 0 obj << /Type /Page /MediaBox [0 0 " + media + b"] >> endobj\n%%EOF\n")
        relative = path.relative_to(self.model.parent)
        if version == 2 and self.building().get("version_no") != 2:
            self.open_second()
        self.sql(f"""UPDATE plan_versions SET status='running', artifact_dir='{relative.parent.as_posix()}',
                  output_refs_json='["file: {relative.as_posix()}"]' WHERE plan_id='p' AND version_no={version};""")
        return path


@pytest.fixture
def project(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(ctl, "_list_live_processes", lambda: dict(agy_pids=[], agy_cmdlines=[], rhino_pids=[]))
    monkeypatch.setattr(ctl, "_agy_command", lambda: ["offline-only"])
    monkeypatch.setattr(ctl, "_start_runner", lambda *args: None)
    return Project(tmp_path, capsys)


def prompt(run):
    return Path(run["prompt_file"]).read_text("utf-8")


def manifest(pdf):
    return f"SAVE: OK\nSHEETS: 1매 · Mixed · A4\nPDF: {pdf.as_posix()}"


def test_review_then_revise_and_execute_in_same_session(project):
    p = project
    p.session(12)
    run = p.dispatch()
    text = prompt(run)
    assert run["action"] == "plan" and "ACTION: PLAN_ONLY" in text and ORIGINAL in text
    assert "defining-goal.md" in text and "SAVE:" not in text and "SHEETS:" not in text
    assert run["resume_agy_conversation_id"] == "session"
    reply = p.ready(run)
    assert reply["status"] == "PLAN_REVIEW" and reply["manifest"]["PDF"] is None
    assert not p.folder.exists() and not Path(run["prompt_file"]).exists()
    status = p.status()
    assert status["proposal"]["plan"]["goal"] == "통과" and status["proposal"]["worker_reply"] == OBSERVATION
    assert "grounding" not in p.state.read_text("utf-8")
    assert "proposal" not in p.call("status")["buildings"]["museum"]
    revision = p.dispatch("--review-note", "반론과 검증 단면을 보완해")
    assert "반론과 검증 단면" in prompt(revision)
    p.sql("UPDATE plan_versions SET grounding='X3 중앙 12m 경간' WHERE plan_id='p';")
    latest = p.ready(revision)
    assert latest["proposal"]["plan"]["grounding"] == "X3 중앙 12m 경간"
    p.execute(reply["review_run"], code=2)
    run = p.execute(latest["review_run"])
    assert run["resume_agy_conversation_id"] == "session"
    assert all(item in prompt(run) for item in ("ACTION: EXECUTE", REVIEW, ORIGINAL, latest["review_run"]))
    pdf = p.pdf()
    done = p.finish(manifest(pdf))
    assert done["status"] == "SUBMITTED" and done["pdf_audit"]["page_count"] == 1
    assert done["pdf_audit"]["all_a4"] and done["pdf_audit"]["sha256_16"]
    assert Path(done["verify_log"]).parent == pdf.parent / "verify"
    assert len(p.building()["progress"]) == 3


def test_submitted_round_survives_draft_revisions_and_rollover(project):
    p = project
    old = p.pdf()
    p.write_state(p.building() | {"last_pdf_path": old.as_posix(), "status": "SUBMITTED"})
    p.session(400, large=True)
    fb = old.parent / "Feedback"
    fb.mkdir()
    (fb / "미술관 연결.png").touch()
    first = p.dispatch("--auto-feedback", "--no-rollover")
    assert "NEXT_PLAN:" in prompt(first) and "미술관 연결.png" in prompt(first)
    returned = p.ready(first, DRAFT)
    assert returned["proposal"]["plan"]["version_no"] == 2 and not (p.folder / "02").exists()
    assert returned["rollover_next_round"] and p.building()["last_pdf_path"] == old.as_posix()
    revision = p.dispatch("--no-rollover", "--review-note", "단차를 대조해")
    assert DRAFT["grounding"] in prompt(revision)
    reviewed = p.ready(revision, DRAFT | {"grounding": "실측 1.5m"})
    execute = p.execute(reviewed["review_run"])
    assert execute["rollover_triggered"] and execute["resume_agy_conversation_id"] is None
    assert all(s in prompt(execute) for s in ("실측 1.5m", "미술관 연결.png", "next_version", "세션 교체", ORIGINAL))
    assert not (p.folder / "02").exists()
    assert p.finish(manifest(p.pdf(2)))["status"] == "SUBMITTED"
    assert old.exists() and not (old.parent / "01").exists()


@pytest.mark.parametrize("change", ["goal", "feedback", "input_refs_json", "version", "target", "model", "file", "response"])
def test_unreviewed_changes_invalidate_the_handoff(project, change):
    p = project
    reply = p.ready(p.dispatch())
    if change == "version":
        p.sql("UPDATE generation_plans SET version_no=2 WHERE plan_id='p';")
    elif change == "target":
        p.sql("UPDATE generation_plan_files SET file_name='other.3dm';")
    elif change == "model":
        p.model.write_bytes(b"changed")
    elif change == "file":
        (p.model.parent / "U8.pdf").touch()
    elif change == "response":
        p.result_path(reply["proc_id"]).write_text("{}", "utf-8")
    else:
        p.sql(f"""UPDATE plan_versions SET {change}='["changed"]' WHERE plan_id='p';""")
    assert "PLAN_REVIEW_STALE" in p.status()["warnings"]
    p.execute(reply["review_run"], "--force", code=2)
    assert p.building()["status"] == "PLAN_REVIEW"


def test_no_automatic_or_cross_plan_execution(project):
    p = project
    p.execute("wrong", code=2)
    run = p.ready(p.dispatch())["review_run"]
    p.dispatch("--action", "execute", "--reviewed-run", run, code=2)
    p.execute(run, "--plan-id", "q", code=2)
    p.execute(run, "--ref", "extra.pdf", code=2)
    p.execute(run, instruction="범위 변경", code=2)
    assert p.status()["review_run"] == run


@pytest.mark.parametrize("reply", ["PLAN_READY: old", "PLAN_READY: {id}", "계획\nPLAN_READY: {id}\nSAVE: OK",
                                   "계획\nPLAN_READY: {id}\nPDF: old.pdf", "계획\nPLAN_READY: {id}\nPLAN_READY: old"])
def test_wrong_or_incomplete_plan_reply_cannot_authorize_execution(project, reply):
    p = project
    run = p.dispatch()
    assert p.finish(reply.format(id=run["run_id"]), code=1)["status"] == "FAILED"
    p.execute(run["run_id"], code=2)


def test_unbound_failure_block_and_retry_preserve_logs(project):
    p = project
    p.sql("""UPDATE plan_versions SET input_refs_json='[]' WHERE plan_id='p';""")
    run = p.dispatch()
    first = p.finish(f"제안\nPLAN_READY: {run['run_id']}", code=1)
    assert "verify_fallback" in first["verify_log"]
    p.dispatch()
    blocked = p.finish("STATUS: BLOCKED_USER\n마크업 판독 불가")
    assert "판독 불가" in blocked["reason"] and blocked["status"] == "BLOCKED_USER"
    p.sql("""UPDATE plan_versions SET input_refs_json='["model"]' WHERE plan_id='p';""")
    p.ready(p.dispatch())
    assert Path(first["verify_log"]).is_file() and Path(blocked["verify_log"]).is_file()
    assert not p.folder.exists()


def test_bound_result_not_ready_duplicate_launch_and_late_notification(project):
    p = project
    run = p.dispatch()
    p.dispatch(code=2)
    proc = run["proc_id"]
    p.call("bind", "--bind", "museum=wrong", code=2)
    p.call("verify", "--building", "museum", "--proc-id", "other", code=2)
    p.call("verify", "--building", "museum", "--proc-id", proc, code=2)
    assert Path(run["prompt_file"]).exists() and p.building()["proc_id"] == proc
    p.dispatch(code=2)
    p.finish("STATUS: BLOCKED_USER", proc=proc)
    p.call("verify", "--building", "museum", "--proc-id", proc, code=2)


@pytest.mark.parametrize(("steps", "large", "expected"), [
    (0, True, False), (399, True, False), (400, False, True), (401, True, True),
    (None, True, True), (None, False, False),
])
def test_step_threshold_and_size_fallback_agree_across_commands(project, steps, large, expected):
    p = project
    p.session(steps, large=large)
    status = p.status()["agy_session"]
    assert status["step_count"] == steps and status["rollover_recommended"] is expected
    kept = p.dispatch("--no-rollover")
    assert not kept["rollover_triggered"]
    assert p.ready(kept)["rollover_next_round"] is expected
    assert p.dispatch()["rollover_triggered"] is expected


def test_custom_limit_new_session_identification_and_approved_cleanup(project):
    p = project
    p.options.extend(["--step-rollover-limit", "7"])
    run = p.dispatch()
    p.session(7, payload=run["run_id"].encode())
    p.write_state(p.building() | {"agy_conversation_id": None})
    assert p.ready(run)["rollover_next_round"] and p.status()["agy_session"]["conversation_id"] == "session"
    clean = p.call("dispatch", "--building", "museum", "--action", "complete")
    assert not clean["rollover_triggered"] and "PLAN_COMPLETE_ONLY" in prompt(clean)
    p.sql("UPDATE plan_versions SET status='completed';")
    done = p.finish("SAVE: OK\nCLEANUP: 1개 정리\nPLAN_STATUS: completed")
    assert done["status"] == "DONE" and p.building()["agy_conversation_id"] is None


def test_chores_without_pdf_and_return_to_planning(project):
    p = project
    old = p.pdf()
    p.write_state(p.building() | {"last_pdf_path": old.as_posix()})
    run = p.dispatch("--action", "chores", instruction="오탈자 정리")
    assert "CHORES_ONLY" in prompt(run)
    result = p.finish("SAVE: OK\n오탈자 정리 및 확인\nCHORES_DONE: " + run["run_id"])
    assert result["status"] == "CHORES_DONE" and result["manifest"]["PDF"] is None
    assert result["verification"] == "오탈자 정리 및 확인"
    assert p.building()["last_pdf_path"] == old.as_posix()
    p.dispatch("--action", "chores", instruction="선 정리")
    assert p.finish("STATUS: NEEDS_PLAN\n경계 판단 필요")["status"] == "NEEDS_PLAN"
    assert p.dispatch()["action"] == "plan"


@pytest.mark.parametrize("error", ["save", "count", "paper", "ref", "path", "date", "no_pdf"])
def test_submissions_need_verified_current_evidence(project, error):
    p = project
    p.dispatch("--action", "chores", instruction="도면 정리 후 PDF 출력")
    pdf = p.pdf(media=b"800 980" if error == "paper" else b"595 842")
    if error == "ref":
        p.sql("""UPDATE plan_versions SET output_refs_json='["other/study.pdf"]';""")
    if error == "path":
        pdf = pdf.rename(p.root / "study.pdf")
    if error == "date":
        os.utime(pdf, (10, 10))
    text = manifest(pdf)
    if error == "count":
        text = text.replace("1매", "3매")
    if error == "save":
        text = text.replace("OK", "ERR")
    if error == "no_pdf":
        text = "SAVE: OK"
    result = p.finish(text, code=1)
    assert result["status"] == "FAILED" and result["discrepancies"] and result["manifest"]["PDF"] is None
    assert not p.building().get("last_pdf_path")


def test_legacy_active_work_can_finish_without_new_review(project):
    p = project
    p.write_state(p.building() | dict(expected_action="work", status="AGY_RUNNING", proc_id="proc_old"))
    result = p.finish(manifest(p.pdf()), proc="proc_old")
    assert result["status"] == "SUBMITTED" and p.dispatch()["action"] == "plan"



@pytest.mark.parametrize("column", ["feedback", "artifact_dir", "status"])
def test_plan_only_rejects_unapproved_changes_to_existing_record(project, column):
    p = project
    run = p.dispatch()
    p.sql(f"UPDATE plan_versions SET {column}='changed' WHERE plan_id='p';")
    reply = p.finish(f"관찰과 제안\nPLAN_READY: {run['run_id']}", code=1)
    assert reply["status"] == "FAILED" and "review_run" not in reply


def test_independent_chores_do_not_require_a_plan(project):
    p = project
    p.write_state({"rhino_file": p.model.as_posix()})
    run = p.dispatch("--action", "chores", instruction="오탈자 정리")
    assert "plan_05-get" not in prompt(run)
    assert p.finish("SAVE: OK\n오탈자 대조 완료\nCHORES_DONE: " + run["run_id"])["status"] == "CHORES_DONE"
    assert not p.folder.exists()


def test_early_exit_and_unrelated_hermes_results_preserve_binding(project, monkeypatch):
    p = project
    run = p.dispatch()
    legacy = p.building()
    legacy.pop("result_source")
    p.write_state(legacy | dict(status="DISPATCHING", proc_id=None))
    proc = "proc_legacy"
    p.call("bind", "--bind", "museum=" + proc)
    path = p.results / (proc + ".json")
    path.write_text(json.dumps(dict(command="cat agy_prompt_other.txt", exit_code=0)), "utf-8")
    p.call("verify", "--building", "museum", "--proc-id", proc, code=2)
    monkeypatch.setattr(ctl, "_list_live_processes", lambda: dict(
        agy_pids=["1"], agy_cmdlines=[{"pid": "1", "cmdline": "agy -p RUN: " + run["run_id"]}], rhino_pids=[]))
    path.write_text(json.dumps(dict(output="", exit_code=-15)), "utf-8")
    p.call("verify", "--building", "museum", "--proc-id", proc, code=2)
    assert p.building()["proc_id"] == proc and Path(run["prompt_file"]).is_file()


def test_submission_with_missing_refs_still_requires_review_of_next_version(project):
    p = project
    p.write_state(p.building() | {"status": "SUBMITTED", "version_no": 1})
    review = p.ready(p.dispatch(), DRAFT)
    assert "next_version" in prompt(p.execute(review["review_run"]))


def test_checkpoint_requires_coordinator_review_and_continues_same_session(project):
    p = project
    p.session(25)
    plan_run = p.dispatch()
    text = prompt(plan_run)
    assert "connect_05-close_session" not in text and "script_04-save_document" not in text
    assert all(x in text for x in ("connect_04-disconnect", "released", "전용", "미확정", "창 유지", "Terminal"))
    reviewed = p.ready(plan_run)
    exec_run = p.execute(reviewed["review_run"])
    exec_prompt = prompt(exec_run)
    assert "STATUS: CHECKPOINT" in exec_prompt and "connect_05-close_session" in exec_prompt
    assert "script_04-save_document" in exec_prompt and "허가된 작업 창만" in exec_prompt
    assert exec_run["resume_agy_conversation_id"] == "session"

    # Worker saves 2.5D bare-plan study, closes Rhino, and returns a checkpoint without final PDF
    p.model.write_bytes(b"2.5d-study-saved")
    cp_reply = p.finish(
        "SAVE: OK\nSTATUS: CHECKPOINT\nCHECKPOINT: 무가구 2.5D 벽체·코어 구획 스터디 저장 완료 (work/study_2d.png)"
    )
    assert cp_reply["status"] == "CHECKPOINT_REVIEW"
    assert cp_reply["review_run"] == exec_run["run_id"]
    assert cp_reply["manifest"]["PDF"] is None
    st = p.status()
    assert st["orchestrate_status"] == "CHECKPOINT_REVIEW"
    assert st["review_run"] == exec_run["run_id"]
    assert "무가구 2.5D" in st["checkpoint"]["summary"]

    # Cannot continue execution without coordinator's explicit reviewed_run + review_note
    p.execute("wrong_run", code=2)
    p.dispatch("--action", "execute", "--reviewed-run", cp_reply["review_run"], code=2)

    # Coordinator reviews checkpoint and instructs worker to continue in the same session
    cont_run = p.dispatch(
        "--action",
        "execute",
        "--reviewed-run",
        cp_reply["review_run"],
        "--review-note",
        "구획 스터디 검토 완료. 작업 이어서 계속 해 — 3D 본 모델링과 A4 도면 세트로 제출해.",
    )
    cont_prompt = prompt(cont_run)
    assert cont_run["resume_agy_conversation_id"] == "session"
    assert "직전 체크포인트" in cont_prompt and "작업 이어서 계속 해" in cont_prompt
    assert "무가구 2.5D" in cont_prompt

    # Final submission succeeds cleanly
    pdf = p.pdf()
    done = p.finish(manifest(pdf))
    assert done["status"] == "SUBMITTED" and done["pdf_audit"]["page_count"] == 1


CHECKPOINT = "SAVE: OK\nSTATUS: CHECKPOINT\nCHECKPOINT: 중간 검토"


@pytest.mark.parametrize("with_output", [False, True])
def test_checkpoint_before_and_after_opening_reviewed_round(project, with_output):
    p = project
    p.session(25)
    first = p.pdf()
    p.write_state(p.building() | dict(status="SUBMITTED", version_no=1, custom={"keep": 42}))
    review = p.ready(p.dispatch(), DRAFT)
    assert "next_version" in prompt(p.execute(review["review_run"]))
    before = p.finish(CHECKPOINT)
    assert before["checkpoint"]["version_no"] == 1
    assert "next_version" in prompt(p.execute(before["review_run"]))
    if with_output:
        p.pdf(2)
    else:
        p.open_second()
    opened = p.finish(CHECKPOINT)
    assert opened["checkpoint"]["version_no"] == 2
    owner = p.call("handoff", "--to", "codex:second")["owner"]
    p.execute(opened["review_run"], code=2)
    p.options[-1] = owner
    p.execute(before["review_run"], code=2)
    for pause_again in (True, False):
        resume = p.execute(p.status()["review_run"])
        assert "start" in prompt(resume) and "next_version" not in prompt(resume)
        assert resume["resume_agy_conversation_id"] == "session"
        if pause_again:
            assert p.finish(CHECKPOINT)["status"] == "CHECKPOINT_REVIEW"
    assert p.finish(manifest(p.pdf(2)))["status"] == "SUBMITTED"
    assert p.building()["custom"] == {"keep": 42}
    assert first.exists() and not (p.folder / "03").exists()


@pytest.mark.parametrize("approved", [None, {"plan_id": "q", "version_no": 2},
                                      {"plan_id": "p", "version_no": 3}])
def test_unproven_checkpoint_target_preserves_review(project, approved):
    p = project
    p.pdf()
    p.execute(p.ready(p.dispatch(), DRAFT)["review_run"])
    review = p.finish(CHECKPOINT)
    b = p.building()
    if approved is None:
        b.pop("approved_proposal_plan")
    else:
        b["approved_proposal_plan"] = approved
    p.write_state(b)
    before = p.state.read_bytes()
    assert "CHECKPOINT_REVIEW_STALE" in p.status()["warnings"]
    assert "CHECKPOINT_REVIEW_STALE" in p.execute(review["review_run"], code=2)
    assert p.state.read_bytes() == before and Path(review["verify_log"]).is_file()


def test_inconsistent_active_and_latest_versions_block_resume(project):
    p = project
    p.execute(p.ready(p.dispatch())["review_run"])
    checkpoint = p.finish(CHECKPOINT)
    saved = p.state.read_bytes()
    p.open_second()
    p.sql("UPDATE generation_plans SET version_no=1 WHERE plan_id='p';")
    assert "CHECKPOINT_REVIEW_STALE" in p.status()["warnings"]
    assert "PLAN_TARGET_REQUIRED" in p.execute(checkpoint["review_run"], code=2)
    assert p.state.read_bytes() == saved


def test_legacy_current_checkpoint_is_unambiguous(project):
    p = project
    p.execute(p.ready(p.dispatch())["review_run"])
    review = p.finish(CHECKPOINT)
    b = p.building()
    b.pop("approved_proposal_plan")
    p.write_state(b)
    assert "start" in prompt(p.execute(review["review_run"]))


@pytest.mark.parametrize("fault", ["log", "ledger"])
def test_failed_verify_write_keeps_binding_and_result(project, monkeypatch, fault):
    p = project
    run = p.dispatch()
    before = p.state.read_bytes()
    write = Path.write_text
    replace = os.replace

    def log_write(path, *args, **kwargs):
        if path.name.startswith("orch_verify_"):
            raise OSError("verify log unavailable")
        return write(path, *args, **kwargs)

    def commit(src, dst):
        if Path(dst) == p.state:
            raise OSError("ledger unavailable")
        return replace(src, dst)

    with monkeypatch.context() as patch:
        if fault == "log":
            patch.setattr(Path, "write_text", log_write)
        else:
            patch.setattr(os, "replace", commit)
        assert "unavailable" in p.finish(OBSERVATION + "\nPLAN_READY: " + run["run_id"], code=2)
    assert p.state.read_bytes() == before and p.result_path(run["proc_id"]).exists()
    p.dispatch(code=2)
    assert p.call(*run["verify_args"])["status"] == "PLAN_REVIEW"
    assert len(p.building()["progress"]) == 1


def test_steer_written_before_failed_ledger_commit(project, monkeypatch):
    p = project
    p.session(10)
    p.dispatch()
    before = p.state.read_bytes()
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("ledger unavailable")
        patch.setattr(ctl, "_atomic_write_json", fail)
        assert "unavailable" in p.call("steer", "--building", "museum", "--message", "보류", code=2)
    assert p.state.read_bytes() == before
    assert p.call("steer", "--building", "museum", "--list")["pending_count"] == 1


def test_live_steer_queue_and_status_tracking(project):
    p = project
    p.session(10)
    p.dispatch()
    queued = p.call("steer", "--building", "museum", "--message", "서측 벽은 유지하고 코어 폭만 먼저 조정해")
    assert queued["status"] == "STEER_QUEUED" and queued["pending_count"] == 1
    assert queued["agy_conversation_id"] == "session"
    assert p.status()["agy_session"]["pending_steers"] == 1

    listed = p.call("steer", "--building", "museum", "--list")
    assert listed["pending_count"] == 1 and "코어 폭만" in listed["entries"][0]["message"]

    cleared = p.call("steer", "--building", "museum", "--clear")
    assert cleared["status"] == "STEER_CLEARED" and cleared["removed"] is True
    assert p.status()["agy_session"]["pending_steers"] == 0


def test_legacy_review_can_be_inherited_then_executed_locally(project):
    p = project
    prepared = p.dispatch()
    legacy = p.building()
    legacy.pop("result_source")
    p.write_state(legacy | dict(proc_id="hermes_1"))
    ready = p.finish(f"{OBSERVATION}\nPLAN_READY: {prepared['run_id']}")
    owner = p.call("handoff", "--to", "antigravity:new")["owner"]
    p.options[-1] = owner
    assert p.status()["proposal"] == ready["proposal"]
    active = p.execute(ready["review_run"])
    assert p.building()["result_source"] == "project"
    # An old Hermes result with exactly this id cannot complete a new run.
    proc = active["proc_id"]
    (p.results / (proc + ".json")).write_text(json.dumps(dict(exit_code=0, output="STATUS: BLOCKED_USER")))
    p.result_path(proc).write_text('{"output":', "utf-8")
    assert p.call(*active["wait_args"], "--timeout", "0", code=3)["status"] == "WAIT_TIMEOUT"
    p.call(*active["verify_args"], code=2)
    assert p.building()["proc_id"] == proc and not p.status()["proc_completed_file_ready"]
    p.dispatch("--force", code=2)


def test_owner_generation_fences_all_writes_including_recovery(project):
    p = project
    p.session(2)
    active = p.dispatch()
    p.call("steer", "--building", "museum", "--message", "원본 확인")
    new = p.call("handoff", "--to", "hermes:second")["owner"]
    before = p.state.read_bytes()
    for cmd in [("steer", "--building", "museum", "--clear"),
                ("steer", "--building", "museum", "--message", "old"),
                ("bind", "--bind", "museum=other"), active["verify_args"],
                ("dispatch", "--building", "museum", "--instruction", "old", "--force"),
                ("handoff", "--to", "codex:stale")]:
        assert "NOT_COORDINATOR" in p.call(*cmd, code=2)
    p.call("claim", "--session", "codex:late", "--take-over", p.owner, code=2)
    assert p.call("steer", "--building", "museum", "--list")["pending_count"] == 1
    assert p.state.read_bytes() == before
    returned = p.call("claim", "--session", "hermes:original", "--take-over", new)["owner"]
    assert returned != p.owner
    assert "NOT_COORDINATOR" in p.call("steer", "--building", "museum", "--clear", code=2)
    p.options[-1] = returned
    assert p.call("steer", "--building", "museum", "--clear")["removed"]


def test_failed_launcher_keeps_previous_review(project, monkeypatch):
    p = project
    plan = p.ready(p.dispatch())
    before = p.state.read_bytes()

    def cannot_launch(*args):
        raise FileNotFoundError("runner missing")

    monkeypatch.setattr(ctl, "_start_runner", cannot_launch)
    assert "runner missing" in p.execute(plan["review_run"], code=2)
    assert p.state.read_bytes() == before and p.status()["proposal"] == plan["proposal"]


# The controller, detached runner and agy stand-in run as separate processes.
# Override the executable in the test driver only. Never consult real workers or DBs.
DRIVER = """
import sys
sys.path.insert(0, sys.argv[1])
import orch_ctl
orch_ctl._agy_command = lambda: [sys.executable, '-I', sys.argv[2]]
orch_ctl._list_live_processes = lambda: dict(agy_pids=[], agy_cmdlines=[], rhino_pids=[])
raise SystemExit(orch_ctl.main(sys.argv[3:]))
"""

STAND_IN = r"""
import json, pathlib, re, sys, time
sys.stdout.reconfigure(encoding="utf-8")
prompt = sys.argv[sys.argv.index("-p")+1]
run = re.search(r"(?m)^RUN: (\w+)", prompt)[1]
with pathlib.Path("calls.jsonl").open("a", encoding="utf-8") as fp:
    fp.write(json.dumps([run, sys.argv[1:]]) + "\n")
deadline = time.monotonic()+20
while not pathlib.Path("finish").exists() and time.monotonic() < deadline:
    time.sleep(.05)
if "fail-worker" in prompt:
    print("STATUS: BLOCKED_USER")
    sys.exit(7)
if "ACTION: PLAN_ONLY" in prompt:
    print("한글 응답\nPLAN_READY: " + run)
elif "ACTION: EXECUTE" in prompt:
    print("SAVE: OK\nSTATUS: CHECKPOINT\nCHECKPOINT: 중간 저장")
else:
    print("SAVE: OK\n실측 확인\nCHORES_DONE: " + run)
"""


def start_cli(p, *args, owner=None):
    worker = p.root / "한글 'worker' & test.py"
    if not worker.exists():
        worker.write_text(STAND_IN, "utf-8")
    cmd = [sys.executable, "-I", "-B", "-c", DRIVER, str(SCRIPT.parent), str(worker),
           "--project-root", str(p.root), "--agy-home", str(p.agy.parent),
           "--hermes-home", str(p.root / "absent")]
    if owner:
        cmd += ["--owner", owner]
    return subprocess.Popen([*cmd, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                            env=dict(os.environ, TEMP=str(p.root), TMP=str(p.root), TMPDIR=str(p.root)))


def collect(cli, code=0):
    out, err = cli.communicate(timeout=30)
    assert cli.returncode == code, (out, err)
    return json.loads(out) if out else err


def test_detached_run_notification_handoff_and_resume(project):
    p = project
    p.session(2)
    instruction = "  시트 'A' \"B\" & $(echo x)\n두 번째 줄  "
    dispatch = ["dispatch", "--building", "museum", "--instruction", instruction]
    # The dispatching terminal exits first and leaves the worker running.
    active = collect(start_cli(p, *dispatch, owner=p.owner))
    try:
        assert collect(start_cli(p, *active["wait_args"], "--timeout", "0"), 3)["status"] == "WAIT_TIMEOUT"
        notify = start_cli(p, *active["wait_args"], "--timeout", "15")
        ag = collect(start_cli(p, "handoff", "--to", "antigravity:ag", owner=p.owner))["owner"]
        assert "NOT_COORDINATOR" in collect(start_cli(p, *active["verify_args"], owner=p.owner), 2)
        assert p.building()["proc_id"] == active["proc_id"]
    finally:
        (p.root / "finish").touch()
    assert collect(notify)["status"] == "RESULT_READY"
    review = collect(start_cli(p, *active["verify_args"], owner=ag))
    assert review["status"] == "PLAN_REVIEW"
    codex = collect(start_cli(p, "handoff", "--to", "codex:cx", owner=ag))["owner"]
    assert p.status()["proposal"]["worker_reply"] == "한글 응답"
    resumed = collect(start_cli(p, *dispatch, "--action", "execute", "--review-note", REVIEW,
                                "--reviewed-run", review["review_run"], owner=codex))
    collect(start_cli(p, *active["wait_args"]), 2)
    collect(start_cli(p, *active["verify_args"], owner=codex), 2)
    assert collect(start_cli(p, *resumed["wait_args"], "--timeout", "15"))["exit_code"] == 0
    assert collect(start_cli(p, *resumed["verify_args"], owner=codex))["status"] == "CHECKPOINT_REVIEW"
    assert p.status()["checkpoint"]["summary"] == "중간 저장"
    calls = [json.loads(line) for line in (p.root / "calls.jsonl").read_text("utf-8").splitlines()]
    assert [run for run, _ in calls] == [active["run_id"], resumed["run_id"]]
    for _, argv in calls:
        assert argv[argv.index("--conversation")+1] == "session" and instruction in argv[argv.index("-p")+1]
    assert not (p.root / "absent").exists()


def test_parallel_buildings_and_duplicate_dispatch(project):
    p = project
    state = json.loads(p.state.read_text("utf-8"))
    state["buildings"]["hall"] = {"rhino_file": str(p.model.with_name("hall.3dm"))}
    p.state.write_text(json.dumps(state), "utf-8")
    command = ["dispatch", "--action", "chores", "--instruction", "정리", "--building"]
    try:
        jobs = [start_cli(p, *command, slug, owner=p.owner) for slug in ("museum", "museum", "hall")]
        results = [job.communicate(timeout=30) for job in jobs]
        assert sorted(job.returncode for job in jobs) == [0, 0, 2], results
        assert any("ERR_CONCURRENT_BUILDING_RUN" in err for _, err in results)
        active = [json.loads(out) for out, _ in results if out]
        assert {r["building"] for r in active} == {"museum", "hall"}
    finally:
        (p.root / "finish").touch()
    for run in active:
        collect(start_cli(p, *run["wait_args"], "--timeout", "15"))
    jobs = [start_cli(p, *r["verify_args"], owner=p.owner) for r in active]
    assert all(collect(j)["status"] == "CHORES_DONE" for j in jobs)
    assert {x["status"] for x in json.loads(p.state.read_text("utf-8"))["buildings"].values()} == {"CHORES_DONE"}
    assert len((p.root / "calls.jsonl").read_text("utf-8").splitlines()) == 2


def test_nonzero_exit_survives_missing_notification(project):
    p = project
    (p.root / "finish").touch()
    run = collect(start_cli(p, "dispatch", "--building", "museum", "--instruction", "fail-worker", owner=p.owner))
    assert collect(start_cli(p, *run["wait_args"], "--timeout", "15"))["exit_code"] == 7
    reply = collect(start_cli(p, *run["verify_args"], owner=p.owner), 1)
    assert reply["status"] == "FAILED" and "NON_ZERO_EXIT_CODE: 7" in reply["discrepancies"]


def test_only_one_coordinator_can_recover_the_same_generation(project):
    p = project
    jobs = [start_cli(p, "claim", "--session", who, "--take-over", p.owner)
            for who in ("antigravity:ag", "codex:cx")]
    replies = [job.communicate(timeout=30) for job in jobs]
    assert sorted(job.returncode for job in jobs) == [0, 2], replies
    winner, = [json.loads(out) for out, _ in replies if out]
    assert winner["previous"] == p.owner and winner["owner"] == p.call("status")["owner"]
    assert any("OWNER_CHANGED" in err for _, err in replies)


def test_identity_mismatch_does_not_consume_result_or_review(project):
    p = project
    active = p.dispatch()
    proc = active["proc_id"]
    path = p.result_path(proc)
    receipt = dict(id=proc, run_id=active["run_id"], building="museum", worker_pid=22,
                   runner_pid=11, started_at=p.building()["dispatched_epoch"])
    path.with_name("started.json").write_text(json.dumps(receipt), "utf-8")
    valid = dict(receipt, exit_code=0, finished_at=receipt["started_at"], output=f"준비\nPLAN_READY: {active['run_id']}")
    for mismatch in [
        dict(worker_pid=100), dict(run_id="other"), dict(building="hall"), dict(started_at=0),
        dict(finished_at=math.nextafter(receipt["started_at"], -math.inf)),
    ]:
        path.write_text(json.dumps(valid | mismatch), "utf-8")
        p.call(*active["verify_args"], code=2)
        assert p.building()["proc_id"] == proc
    path.write_text(json.dumps(valid), "utf-8")
    assert p.call(*active["verify_args"])["status"] == "PLAN_REVIEW"
    assert "NO_RUNNING_WORKER" in p.call("steer", "--building", "museum", "--message", "늦은 지시", code=2)
