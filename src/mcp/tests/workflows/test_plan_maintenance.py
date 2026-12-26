"""Offline maintenance must never split a project or overwrite its artifacts."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import UUID

import pytest

from rhinobeyond.plan import align_project_file_ids as align
from rhinobeyond.plan import migrate_plan_folders as migrate


def project(root, storage=".rhinobeyond", folder="plan_A", version="Version_01"):
    rel = f"{storage}/produced/{folder}"
    source = root / rel / version
    source.mkdir(parents=True)
    (source / "submission.pdf").write_bytes(b"submission")
    db = root / storage / "scene.sqlite3"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript("""
            CREATE TABLE project_files(file_name TEXT PRIMARY KEY);
            INSERT INTO project_files VALUES ('a.3dm');
            CREATE TABLE generation_plan_files(plan_id TEXT, file_name TEXT, position INTEGER);
            INSERT INTO generation_plan_files VALUES ('plan_A','a.3dm',0);
            CREATE TABLE generation_plans(plan_id TEXT, artifact_dir TEXT, parent_plan_json TEXT, updated_at TEXT);
            CREATE TABLE plan_versions(plan_id TEXT, version_no INTEGER, artifact_dir TEXT,
                input_refs_json TEXT, output_refs_json TEXT, artifact_refs_json TEXT, updated_at TEXT);
        """)
        conn.execute("INSERT INTO generation_plans VALUES ('plan_A',?,'[]','')", (rel,))
        conn.execute("INSERT INTO plan_versions VALUES ('plan_A',1,?,'[]','[]','[]','')", (f"{rel}/{version}",))
    return db, source


def snapshot(root):
    return {p.relative_to(root): sha256(p.read_bytes()).hexdigest() if p.is_file() else None
            for p in root.rglob("*")}


def run(command, root, db, **options):
    if command == "align":
        return align.align_database(db, migrate_folders=True, rename_version_dirs=True, **options)
    return migrate.migrate_project_plans(root, db_path=db, **options)


@pytest.mark.parametrize("command", ["align", "migrate"])
@pytest.mark.parametrize("collision", [False, True])
def test_legacy(tmp_path, command, collision):
    db, source = project(tmp_path, ".almond", version="01")
    if collision:
        target = tmp_path / ".rhinobeyond/produced/plan_A/01"
        target.mkdir(parents=True)
        (target / "other.pdf").write_bytes(b"other")
    before = snapshot(tmp_path)
    try:
        with pytest.raises(ValueError, match="review"):
            run(command, tmp_path, db, backup=True)
    finally:
        assert snapshot(tmp_path) == before


@pytest.mark.parametrize("command", ["align", "migrate"])
@pytest.mark.parametrize("case", ["coexist", "other", "nested", "hardlink", "pending", "sidecar"])
def test_reject_before_open(tmp_path, command, case, monkeypatch):
    root = tmp_path / ".almond" / "nested" if case == "nested" else tmp_path
    db, source = project(root)
    if case == "coexist":
        project(root, ".almond")
    elif case == "other":
        other = db.with_name("other.sqlite3")
        other.write_bytes(db.read_bytes())
        db = other
    elif case == "hardlink":
        (tmp_path / "copy").hardlink_to(source / "submission.pdf")
    elif case == "pending":
        (db.parent / "workspace-rename.json").write_text("{}")
    elif case == "sidecar":
        db.with_name(db.name + "-wal").write_bytes(b"pending")
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: pytest.fail("opened DB"))
    before = snapshot(tmp_path)
    with pytest.raises(ValueError):
        run(command, root, db, backup=True)
    assert snapshot(tmp_path) == before


def test_foreign_db(tmp_path, monkeypatch):
    other, _ = project(tmp_path / "other")
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: pytest.fail("opened DB"))
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="review"):
        migrate.migrate_project_plans(tmp_path, db_path=other)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("command", ["align", "migrate"])
@pytest.mark.parametrize("sql", [
    "UPDATE generation_plans SET artifact_dir='.almond/produced/plan_A'",
    "UPDATE generation_plans SET artifact_dir='.rhinobeyond/produced/../plan_A'",
    "UPDATE plan_versions SET artifact_dir='.rhinobeyond/produced/plan_B/01'",
    "UPDATE generation_plans SET plan_id='../escape'",
    "UPDATE plan_versions SET version_no=-1",
    "UPDATE plan_versions SET output_refs_json='[\"file: .rhinobeyond/produced/../../escape\"]'",
    "UPDATE plan_versions SET input_refs_json='bad json'",
    "INSERT INTO plan_versions SELECT * FROM plan_versions",
    "ALTER TABLE project_files ADD COLUMN file_id TEXT DEFAULT '../escape'",
])
def test_invalid_rows(tmp_path, command, sql, monkeypatch):
    db, _ = project(tmp_path)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(sql)
    before = snapshot(tmp_path)
    monkeypatch.setattr(Path, "rename", lambda *a: pytest.fail("moved before validation"))
    with pytest.raises(ValueError):
        run(command, tmp_path, db, backup=True)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("owners", [
    {"../outside": "a.3dm"}, {"missing": "a.3dm"}, {"plan_A": "wrong.3dm"},
    {"plan_A": "a.3dm", "PLAN_A": "a.3dm"}, {"plan_A": "a.3dm"},
])
def test_bad_owner(tmp_path, owners):
    db, _ = project(tmp_path)
    before = snapshot(tmp_path)
    with pytest.raises(ValueError):
        run("align", tmp_path, db, backup=True, extra_owners=owners)
    assert snapshot(tmp_path) == before


def test_cli_duplicate_owner(tmp_path):
    db, _ = project(tmp_path)
    before = snapshot(tmp_path)
    with pytest.raises(SystemExit) as exc:
        align.main(["--db", str(db), "--migrate-folders", "--extra-owner", "x=a.3dm", "--extra-owner", "X=a.3dm"])
    assert exc.value.code == 2
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("command", ["align", "migrate"])
def test_collision_precedes_backup_and_moves(tmp_path, command, monkeypatch):
    db, source = project(tmp_path)
    target = source.with_name("01")
    target.mkdir()
    (target / "other.pdf").write_bytes(b"other")
    before = snapshot(tmp_path)
    monkeypatch.setattr(Path, "rename", lambda *a: pytest.fail("moved before validation"))
    with pytest.raises((RuntimeError, FileExistsError)):
        run(command, tmp_path, db, backup=True)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("command", ["align", "migrate"])
@pytest.mark.parametrize("failure", ["move", "sql", "post"])
def test_reverse_moves_and_sql(tmp_path, command, failure, monkeypatch):
    from rhinobeyond.plan import maintenance

    db, source = project(tmp_path, folder="dated")
    (source.parent / "note.txt").write_bytes(b"extras")
    if failure == "sql":
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("""CREATE TRIGGER stop BEFORE UPDATE ON plan_versions
                            BEGIN SELECT RAISE(ABORT, 'injected'); END""")
    elif failure == "move":
        rename = Path.rename
        calls = 0

        def fail_second(src, dst):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected")
            return rename(src, dst)

        monkeypatch.setattr(Path, "rename", fail_second)
    else:
        validate = maintenance._validate

        def post(conn, root):
            result = validate(conn, root)
            if conn.total_changes:
                raise RuntimeError("injected")
            return result

        monkeypatch.setattr(maintenance, "_validate", post)
    before = snapshot(tmp_path)
    with pytest.raises((OSError, sqlite3.IntegrityError, RuntimeError), match="injected"):
        run(command, tmp_path, db, backup=False)
    assert snapshot(tmp_path) == before


def test_reverse_never_overwrites_concurrent_file(tmp_path, monkeypatch):
    from rhinobeyond.plan import maintenance

    db, source = project(tmp_path)
    original = db.read_bytes()
    validate = maintenance._validate

    def concurrent(conn, root):
        result = validate(conn, root)
        if conn.total_changes:
            source.mkdir()
            (source / "submission.pdf").write_bytes(b"concurrent")
            raise RuntimeError("injected")
        return result

    monkeypatch.setattr(maintenance, "_validate", concurrent)
    with pytest.raises(RuntimeError, match="Manual recovery") as exc:
        migrate.migrate_project_plans(tmp_path, backup=True)
    assert str(source) in str(exc.value) and str(source.with_name("01")) in str(exc.value)
    assert (source / "submission.pdf").read_bytes() == b"concurrent"
    assert (source.with_name("01") / "submission.pdf").read_bytes() == b"submission"
    assert db.read_bytes() == next(db.parent.glob("scene.sqlite3.bak-*")).read_bytes() == original


@pytest.mark.parametrize("command", ["align", "migrate"])
def test_backup_success_and_repeat(tmp_path, command):
    db, source = project(tmp_path, folder="dated")
    original = db.read_bytes()
    before = snapshot(tmp_path)
    run(command, tmp_path, db, dry_run=True, backup=True)
    assert snapshot(tmp_path) == before
    report = run(command, tmp_path, db, backup=True)
    assert Path(report["backup_path"]).read_bytes() == original
    assert not source.exists()
    with closing(sqlite3.connect(db)) as conn:
        version = conn.execute("SELECT artifact_dir FROM plan_versions").fetchone()[0]
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    target = tmp_path / version
    assert target.name == "01" and (target / "submission.pdf").read_bytes() == b"submission"
    run(command, tmp_path, db, backup=False)
    assert (target / "submission.pdf").read_bytes() == b"submission"


@pytest.mark.parametrize("command", ["align", "migrate"])
def test_busy_project_lease(tmp_path, command, monkeypatch):
    db, _ = project(tmp_path)
    lease = db.parent / "rhino.lock"
    lease.touch()
    before = snapshot(tmp_path)
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: pytest.fail("opened DB"))
    with lease.open("rb"), pytest.raises((OSError, ValueError)):
        run(command, tmp_path, db, backup=True)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("command", ["align", "migrate"])
def test_foreign_model_location(tmp_path, command):
    db, _ = project(tmp_path)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE _project_file_locations(file_name TEXT, model_path TEXT)")
        conn.execute("INSERT INTO _project_file_locations VALUES('a.3dm', ?)", (str(tmp_path / "other/a.3dm"),))
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="Model location"):
        run(command, tmp_path, db, backup=True)
    assert snapshot(tmp_path) == before


def test_existing_backup_not_replaced(tmp_path):
    db, _ = project(tmp_path)
    db.with_suffix(".sqlite3.before_file_id").write_bytes(b"previous backup")
    before = snapshot(tmp_path)
    with pytest.raises(FileExistsError):
        run("align", tmp_path, db, backup=True)
    assert snapshot(tmp_path) == before


def test_version_only_and_explicit_owner(tmp_path):
    db, source = project(tmp_path)
    orphan = source.parent.parent / "notes"
    orphan.mkdir()
    (orphan / "memo").write_bytes(b"memo")
    report = align.align_database(db, rename_version_dirs=True)
    assert report["renamed_version_dirs"] == 1
    assert (source.with_name("01") / "submission.pdf").read_bytes() == b"submission"
    report = align.align_database(db, migrate_folders=True, extra_owners={"notes": "a.3dm"})
    assert report["ok"] and len(report["planned_top_moves"]) == 2
    with closing(sqlite3.connect(db)) as conn:
        fid = conn.execute("SELECT file_id FROM project_files").fetchone()[0]
    assert (orphan.parent / fid / "notes/memo").read_bytes() == b"memo"


def test_alignment_strict_audit_before_commit(tmp_path, monkeypatch):
    db, _ = project(tmp_path)
    before = snapshot(tmp_path)
    results = iter([(1, 10), (1, 11)])
    monkeypatch.setattr(align, "_tree_stats", lambda root: next(results))
    with pytest.raises(RuntimeError, match="strict audit"):
        run("align", tmp_path, db)
    assert snapshot(tmp_path) == before


def test_unowned_version_directory(tmp_path):
    db, source = project(tmp_path)
    (source.parent / "Version_1").mkdir()
    before = snapshot(tmp_path)
    with pytest.raises(ValueError):
        run("align", tmp_path, db, backup=True)
    assert snapshot(tmp_path) == before


def _references_project(root, *, hyphen, others, own=False, version="01", flat=False):
    ids = {name: str(UUID(ch * 32)) if hyphen else ch * 32 for name, ch in zip("abc", "123")}
    if others == "cb":
        ids["b"], ids["c"] = ids["c"], ids["b"]
    folder = f"{ids['a']}/shared" if own else "shared" if flat else "dated"
    db, _ = project(root, folder=folder, version=version)
    raw = "file: .rhinobeyond/produced/shared/01/submission.pdf"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("ALTER TABLE project_files ADD COLUMN file_id TEXT")
        conn.execute("UPDATE project_files SET file_id=?", (ids["a"],))
        conn.execute("UPDATE plan_versions SET output_refs_json=?", (json.dumps([raw]),))
        for name in others:
            plan = "plan_" + name
            directory = f".rhinobeyond/produced/{ids[name]}/shared"
            conn.execute("INSERT INTO project_files VALUES (?,?)", (name + ".3dm", ids[name]))
            conn.execute("INSERT INTO generation_plans VALUES (?,?,'[]','')", (plan, directory))
            conn.execute("INSERT INTO generation_plan_files VALUES (?,?,0)", (plan, name + ".3dm"))
            rel = f"{directory}/{version}"
            conn.execute("INSERT INTO plan_versions VALUES (?,1,?,'[]','[]','[]','')", (plan, rel))
            (root / rel).mkdir(parents=True)
            (root / rel / "submission.pdf").write_bytes(name.encode())
    return db, ids, raw


def _outputs(db):
    with closing(sqlite3.connect(db)) as conn:
        return json.loads(conn.execute(
            "SELECT output_refs_json FROM plan_versions WHERE plan_id='plan_A' AND version_no=1"
        ).fetchone()[0])


@pytest.mark.parametrize("hyphen", [False, True])
@pytest.mark.parametrize("others,version", [("bc", "01"), ("cb", "01"), ("b", "01"), ("b", "Version_01")])
def test_unproven_reference_blocks_before_changes(tmp_path, hyphen, others, version):
    db, ids, raw = _references_project(tmp_path, hyphen=hyphen, others=others, version=version)
    before = snapshot(tmp_path)
    opts = dict(rename_version_dirs=True, backup=True)
    preview = align.align_database(db, dry_run=True, **opts)
    assert snapshot(tmp_path) == before
    assert not preview["ok"]
    conflict, = preview["collisions"]
    assert (conflict["plan_id"], conflict["version_no"], conflict["column"], conflict["index"]) == (
        "plan_A", 1, "output_refs_json", 0
    )
    assert conflict["path"] == raw
    assert set(conflict["candidates"]) == {
        f".rhinobeyond/produced/{ids[letter]}/shared/{version}/submission.pdf" for letter in others
    }
    with pytest.raises(RuntimeError, match="output_refs_json"):
        align.align_database(db, **opts)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("hyphen", [False, True])
@pytest.mark.parametrize("version", ["01", "Version_01"])
def test_owned_reference_resolved_across_version_move(tmp_path, hyphen, version):
    db, ids, raw = _references_project(tmp_path, hyphen=hyphen, others="", own=True, version=version)
    assert align.align_database(db, dry_run=True, rename_version_dirs=True)["ok"]
    assert _outputs(db) == [raw]
    report = align.align_database(db, rename_version_dirs=True)
    assert report["ok"] and report["post_missing_refs_count"] == 0
    assert _outputs(db) == [raw.replace("/shared/", f"/{ids['a']}/shared/")]


def test_actual_cross_reference_and_moved_flat_source(tmp_path):
    db, ids, raw = _references_project(tmp_path, hyphen=False, others="b", flat=True, version="Version_01")
    local = raw.replace("/01/", "/Version_01/")
    foreign = local.replace("/shared/", f"/{ids['b']}/shared/")
    missing = raw.replace("submission.pdf", "absent.pdf")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE plan_versions SET output_refs_json=? WHERE plan_id='plan_A'",
                     (json.dumps([local, foreign, missing]),))
    before = snapshot(tmp_path)
    assert run("align", tmp_path, db, dry_run=True)["ok"]
    assert snapshot(tmp_path) == before
    report = run("align", tmp_path, db)
    assert report["ok"] and report["post_missing_refs_count"] == 1
    assert _outputs(db) == [raw.replace("/shared/", f"/{ids['a']}/shared/"),
                            raw.replace("/shared/", f"/{ids['b']}/shared/"), missing]


def test_existing_flat_reference_wins_over_already_moved_copy(tmp_path):
    db, _, raw = _references_project(tmp_path, hyphen=True, others="b", flat=True)
    assert align.align_database(db, rename_version_dirs=True)["ok"]
    assert _outputs(db) == [raw]


def test_another_plan_same_file_is_not_ownership(tmp_path):
    db, ids, raw = _references_project(tmp_path, hyphen=True, others="")
    folder = f".rhinobeyond/produced/{ids['a']}/shared"
    (tmp_path / folder / "01").mkdir(parents=True)
    (tmp_path / folder / "01/submission.pdf").write_bytes(b"other plan")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO generation_plans VALUES ('other',?,'[]','')", (folder,))
        conn.execute("INSERT INTO generation_plan_files VALUES ('other','a.3dm',0)")
        conn.execute("INSERT INTO plan_versions VALUES ('other',1,?,'[]','[]','[]','')", (folder + "/01",))
    before = snapshot(tmp_path)
    preview = align.align_database(db, dry_run=True, rename_version_dirs=True)
    assert not preview["ok"] and preview["collisions"][0]["path"] == raw
    assert snapshot(tmp_path) == before


def test_missing_ref_cannot_borrow_another_version(tmp_path):
    db, ids, _ = _references_project(tmp_path, hyphen=False, others="", own=True)
    other = f".rhinobeyond/produced/{ids['a']}/shared/02"
    (tmp_path / other).mkdir()
    (tmp_path / other / "submission.pdf").write_bytes(b"revision two")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE plan_versions SET output_refs_json=replace(output_refs_json,'/01/','/02/')")
        conn.execute("INSERT INTO plan_versions VALUES ('plan_A',2,?,'[]','[]','[]','')", (other,))
    before = snapshot(tmp_path)
    preview = align.align_database(db, dry_run=True, rename_version_dirs=True)
    assert not preview["ok"] and preview["collisions"][0]["candidates"] == [f"{other}/submission.pdf"]
    assert snapshot(tmp_path) == before


def test_missing_ref_cannot_become_foreign_after_move(tmp_path):
    db, ids, raw = _references_project(tmp_path, hyphen=False, others="b", version="Version_01")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE plan_versions SET output_refs_json=? WHERE plan_id='plan_A'",
                     (json.dumps([raw.replace("/shared/", f"/{ids['b']}/shared/")]),))
    before = snapshot(tmp_path)
    preview = run("align", tmp_path, db, dry_run=True)
    assert not preview["ok"]
    assert preview["collisions"][0]["targets"] == [
        f".rhinobeyond/produced/{ids['b']}/shared/01/submission.pdf"
    ]
    with pytest.raises(RuntimeError, match="unproven_reference"):
        run("align", tmp_path, db, backup=True)
    assert snapshot(tmp_path) == before


def test_missing_ref_does_not_rename_arbitrary_path_segments(tmp_path):
    db, ids, _ = _references_project(tmp_path, hyphen=True, others="", own=True)
    folder = f".rhinobeyond/produced/{ids['a']}/shared/01"
    (tmp_path / folder / "02").mkdir()
    (tmp_path / folder / "02/report.pdf").write_bytes(b"unrelated")
    missing = f"{folder}/Version_02/report.pdf"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE plan_versions SET output_refs_json=?", (json.dumps([missing]),))
    report = align.align_database(db, rename_version_dirs=True)
    assert report["ok"] and report["post_missing_refs_count"] == 1
    assert _outputs(db) == [missing]


@pytest.mark.parametrize("case", ["unassigned", "nested", "multiple"])
def test_missing_input_needs_unique_file_plan_and_version(tmp_path, case):
    others = "b" if case == "multiple" else ""
    db, ids, raw = _references_project(tmp_path, hyphen=False, others=others, own=True)
    with closing(sqlite3.connect(db)) as conn, conn:
        if case == "unassigned":
            conn.execute("DELETE FROM generation_plan_files")
        if case == "nested":
            nested = f".rhinobeyond/produced/{ids['a']}/shared/01/nested"
            (tmp_path / nested / "01").mkdir(parents=True)
            (tmp_path / nested / "01/submission.pdf").write_bytes(b"nested")
            conn.execute("INSERT INTO generation_plans VALUES ('nested',?,'[]','')", (nested,))
            conn.execute("INSERT INTO generation_plan_files VALUES ('nested','a.3dm',0)")
            conn.execute("INSERT INTO plan_versions VALUES ('nested',1,?,'[]','[]','[]','')", (nested + "/01",))
            raw = raw.replace("/shared/", "/shared/01/nested/")
        conn.execute("UPDATE plan_versions SET output_refs_json='[]', input_refs_json=? WHERE plan_id='plan_A'",
                     (json.dumps(["layout: A", raw]),))
    before = snapshot(tmp_path)
    preview = align.align_database(db, dry_run=True, rename_version_dirs=True)
    assert not preview["ok"]
    conflict, = preview["collisions"]
    assert conflict["column"] == "input_refs_json" and conflict["index"] == 1
    with pytest.raises(RuntimeError, match="unproven_reference"):
        align.align_database(db, backup=True, rename_version_dirs=True)
    assert snapshot(tmp_path) == before


def test_missing_submission_is_not_recovered_from_same_named_directory(tmp_path):
    db, ids, raw = _references_project(tmp_path, hyphen=True, others="", own=True)
    folder = tmp_path / ".rhinobeyond/produced" / ids["a"] / "shared/01/submission.pdf"
    folder.rename(folder.with_name("actual.pdf"))
    folder.mkdir()
    before = snapshot(tmp_path)
    preview = align.align_database(db, rename_version_dirs=True, dry_run=True)
    assert preview["ok"] and preview["pre_missing_refs_count"] == 1
    assert snapshot(tmp_path) == before

    report = align.align_database(db, rename_version_dirs=True)
    assert (_outputs(db), report["post_missing_refs_count"]) == ([raw], 1)
    assert folder.is_dir()


@pytest.mark.parametrize("kind", ["file:", "파일:"])
def test_explicit_file_ignores_directory_candidate(tmp_path, kind):
    db, ids, raw = _references_project(tmp_path, hyphen=True, others="", own=True)
    version = tmp_path / ".rhinobeyond/produced" / ids["a"] / "shared/01"
    folder = version / "submission.pdf"
    folder.rename(version / "actual.pdf")
    folder.mkdir()
    missing = raw.replace("file:", kind)
    exact = missing.replace("/shared/", f"/{ids['a']}/shared/")
    regular = missing.replace("submission.pdf", "actual.pdf")
    untyped = raw.removeprefix("file: ")
    refs = [missing, exact, regular, untyped]
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE plan_versions SET output_refs_json=?", (json.dumps(refs),))
    before = snapshot(tmp_path)
    preview = align.align_database(db, rename_version_dirs=True, dry_run=True)
    assert snapshot(tmp_path) == before
    assert preview["ok"]
    assert [item["path"] for item in preview["pre_missing_refs"]] == refs

    report = align.align_database(db, rename_version_dirs=True)
    assert report["ok"] and report["post_missing_refs_count"] == 2
    assert _outputs(db) == [missing, exact, regular.replace("/shared/", f"/{ids['a']}/shared/"),
                            untyped.replace("/shared/", f"/{ids['a']}/shared/")]
    assert folder.is_dir() and (version / "actual.pdf").read_bytes() == b"submission"


@pytest.mark.parametrize("directory_owner", ["a", "b"])
def test_file_and_directory_candidates_keep_ambiguity_guard(tmp_path, directory_owner):
    db, ids, raw = _references_project(tmp_path, hyphen=False, others="b", own=True)
    folder = tmp_path / ".rhinobeyond/produced" / ids[directory_owner] / "shared/01/submission.pdf"
    folder.rename(folder.with_name("actual.pdf"))
    folder.mkdir()
    before = snapshot(tmp_path)
    preview = align.align_database(db, dry_run=True, rename_version_dirs=True)
    assert not preview["ok"]
    collision, = preview["collisions"]
    assert collision["path"] == raw and len(collision["candidates"]) == 2
    with pytest.raises(RuntimeError, match="unproven_reference"):
        align.align_database(db, backup=True, rename_version_dirs=True)
    assert snapshot(tmp_path) == before


def test_directory_move_preserves_existing_paths_and_missing_file_status(tmp_path):
    db, version = project(tmp_path)
    (version / "folder.pdf").mkdir()
    rel = version.relative_to(tmp_path).as_posix()
    refs = [f"{rel}/folder.pdf", f"파일: {rel}/folder.pdf", f"file: {rel}/submission.pdf"]
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE plan_versions SET output_refs_json=?", (json.dumps(refs),))
    report = run("align", tmp_path, db)
    assert report["ok"] and report["pre_missing_refs_count"] == report["post_missing_refs_count"] == 1
    with closing(sqlite3.connect(db)) as conn:
        target = conn.execute("SELECT artifact_dir FROM plan_versions").fetchone()[0]
    assert target.endswith("/plan_A/01")
    assert _outputs(db) == [item.replace(rel, target) for item in refs]
    assert (tmp_path / target / "folder.pdf").is_dir()
    assert (tmp_path / target / "submission.pdf").read_bytes() == b"submission"
