"""Migrate legacy catalog keys and Plan targets without conflating documents."""
import json
import ntpath
import re

from rhinobeyond.scene.schema import initialize_file_views, migrate_scene_file_keys


TARGET_FILE_LABEL = re.compile(r'^(?:대상\s*(?:파일|모델|문서)|target\s+(?:file|model|document))\s*[:：]\s*(.+)$',
                               re.IGNORECASE)
FILE_EXCLUSION = re.compile(r'(?:제외|(?:참고|참조)(?:용|만|\s*전용)|^(?:참고|참조)\s*[:：]|'
                            r'(?:수정|편집|변경)\s*(?:금지|하지\s*(?:않|말))|'
                            r'\b(?:exclud(?:e[ds]?|ing)|reference[- ]only|for reference|read[- ]only|'
                            r'do not (?:edit|modify)|not a target)\b)', re.IGNORECASE)


def migrate_plan_files(connection):
    # Table creation, archived evidence and assignments share the initialization
    # transaction. A later open must never reapply links a user has edited.
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='generation_plan_files'").fetchone():
        return []
    phase_columns = {row["name"] for row in connection.execute("PRAGMA table_info(generation_phases)")}
    has_legacy_phase_files = bool({"file_name", "project_file_id"} & phase_columns) or bool(
        connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='generation_phase_files'").fetchone()
    )
    if not has_legacy_phase_files:
        connection.execute('''CREATE TABLE IF NOT EXISTS generation_plan_files(
            plan_id TEXT NOT NULL REFERENCES generation_plans(plan_id) ON DELETE CASCADE,
            file_name TEXT NOT NULL REFERENCES project_files(file_name) ON DELETE RESTRICT,
            position INTEGER NOT NULL CHECK(position>=0),
            PRIMARY KEY(plan_id,file_name), UNIQUE(plan_id,position))''')
        return []
    _prepare_legacy_phase_files(connection)
    migrate_project_file_keys(connection)
    conflict = connection.execute('''SELECT p.phase_id FROM generation_phases p
        WHERE p.file_name IS NOT NULL AND NOT EXISTS (SELECT 1 FROM generation_phase_files f
            WHERE f.phase_id=p.phase_id AND f.position=0 AND f.file_name=p.file_name COLLATE NOCASE) LIMIT 1''').fetchone()
    if conflict:
        raise ValueError(f"Conflicting legacy file assignments in Phase {conflict[0]} prevent a lossless migration.")

    connection.execute('ALTER TABLE generation_phase_files RENAME TO _legacy_phase_file_candidates')
    connection.execute('ALTER TABLE generation_phases DROP COLUMN file_name')
    connection.execute('''CREATE TABLE generation_plan_files(
        plan_id TEXT NOT NULL REFERENCES generation_plans(plan_id) ON DELETE CASCADE,
        file_name TEXT NOT NULL REFERENCES project_files(file_name) ON DELETE RESTRICT,
        position INTEGER NOT NULL CHECK(position>=0),
        PRIMARY KEY(plan_id,file_name), UNIQUE(plan_id,position))''')
    locations = {ntpath.normcase(ntpath.normpath(row['model_path'])): ntpath.normcase(row['file_name'])
                 for row in connection.execute('SELECT file_name,model_path FROM _project_file_locations')}
    names = {ntpath.normcase(row[0]): row[0] for row in connection.execute(
        'SELECT file_name FROM project_files WHERE registered=1')}
    revised = []
    for plan in connection.execute('SELECT plan_id,title FROM generation_plans'):
        targets = _legacy_plan_targets(connection, plan, names, locations)
        if targets:
            connection.executemany('INSERT INTO generation_plan_files(plan_id,file_name,position) VALUES(?,?,?)',
                                   [(plan['plan_id'], name, pos) for pos, name in enumerate(targets)])
            revised.append(plan['plan_id'])
    return revised


def _legacy_plan_targets(connection, plan, names, locations):
    # A Scene or Holon may have moved since the Plan ran. Only the Plan's own
    # declarations and evidence of writing an original can identify its target.
    plan_id = plan['plan_id']
    written = []
    declaration_texts = [plan['title']]
    work_texts = []
    for row in connection.execute('''SELECT version_no, grounding, goal, output_refs_json, takeaways, design_rationale
            FROM plan_versions WHERE plan_id=? ORDER BY version_no''', (plan_id,)):
        if row['version_no'] == 1:
            declaration_texts.append(row['goal'])
        else:
            work_texts.append(row['goal'])
        work_texts.extend([row['grounding'], row['takeaways'], row['design_rationale']])
        # Exports and input references can name another document or a copy.
        # Only an output to the catalog's exact original path supports assignment.
        for path in json.loads(row['output_refs_json']):
            if isinstance(path, str) and ntpath.isabs(path):
                original = locations.get(ntpath.normcase(ntpath.normpath(path)))
                if original:
                    written.append(original)

    plan_targets, plan_exclusions = _declared_files(declaration_texts, names)
    work_targets, work_exclusions = _declared_files(work_texts, names)
    eligible = plan_targets or work_targets or written
    # Subsequent work can change the target. A conflicting declaration or a
    # write outside the declared scope requires reading the Plan in context.
    if set(work_targets + written).difference(eligible):
        return []
    exclusions = plan_exclusions | work_exclusions
    return [names[key] for key in dict.fromkeys(eligible) if key in names and key not in exclusions]


def _declared_files(texts, names):
    declared, excluded = [], set()
    for text in texts:
        bare = ntpath.normcase(text.strip('`"\' '))
        if bare in names:
            declared.append(bare)
            continue
        for line in text.splitlines():
            match = TARGET_FILE_LABEL.fullmatch(line.strip())
            if match:
                value = ntpath.normcase(match.group(1).strip('`"\' '))
                declared.extend([value] if value in names else [item.strip('`"\' ') for item in value.split(',')])
                continue
            for clause in re.split(r'[,;]|(?<=[.!?])\s+', line):
                if FILE_EXCLUSION.search(clause.strip()):
                    excluded.update(key for key in names if key in ntpath.normcase(clause))
    return declared, excluded


def _is_legacy_file_id_pk(connection):
    return any(row["name"] == "file_id" and row["pk"] for row in connection.execute("PRAGMA table_info(project_files)"))


def _prepare_legacy_phase_files(connection):
    # The oldest schema stored a single ID; later stores used ordered IDs
    # or filenames. Normalize that evidence before replacing the catalog key.
    key, singular = ('file_id', 'project_file_id') if _is_legacy_file_id_pk(connection) else ('file_name', 'file_name')
    connection.execute(f'''CREATE TABLE IF NOT EXISTS generation_phase_files(
        phase_id TEXT NOT NULL REFERENCES generation_phases(phase_id) ON DELETE CASCADE,
        {key} TEXT NOT NULL REFERENCES project_files({key}) ON DELETE RESTRICT,
        position INTEGER NOT NULL CHECK(position>=0),
        PRIMARY KEY(phase_id,{key}), UNIQUE(phase_id,position))''')
    connection.execute(f'''INSERT INTO generation_phase_files(phase_id,{key},position)
        SELECT phase_id,{singular},0 FROM generation_phases p WHERE {singular} IS NOT NULL
        AND NOT EXISTS(SELECT 1 FROM generation_phase_files f WHERE f.phase_id=p.phase_id)''')


def check_file_name_collisions(connection):
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(project_files)")}
    legacy_keys = _is_legacy_file_id_pk(connection)
    files = {}
    if legacy_keys:
        has_locations = connection.execute("SELECT 1 FROM sqlite_master WHERE name='_project_file_locations'").fetchone()
        location = "l.model_path" if has_locations else "NULL AS model_path"
        join = "LEFT JOIN _project_file_locations l ON l.file_id=f.file_id" if has_locations else ""
        for row in connection.execute(f"SELECT f.file_name,{location} FROM project_files f {join} ORDER BY f.file_name,f.file_id"):
            files.setdefault(ntpath.normcase(row["file_name"]), []).append((row["file_name"], row["model_path"]))
    # The oldest registry acquires file records from its saved model paths
    # during migration. Detect those collisions in the read-only preflight too.
    component_columns = {r["name"] for r in connection.execute("PRAGMA table_info(components)")}
    if (legacy_keys or not columns) and "model_path" in component_columns:
        for row in connection.execute("SELECT DISTINCT model_path FROM components WHERE model_path IS NOT NULL ORDER BY model_path"):
            path = row[0]
            name = ntpath.basename(path)
            entries = files.setdefault(ntpath.normcase(name), [])
            key = ntpath.normcase(ntpath.normpath(path))
            if any(bound and ntpath.normcase(ntpath.normpath(bound)) == key for _, bound in entries):
                continue
            unnamed = next((i for i, (_, bound) in enumerate(entries) if not bound), None)
            if unnamed is None:
                entries.append((name, path))
            else:
                entries[unnamed] = (entries[unnamed][0], path)
    collisions = [rows for rows in files.values() if len(rows) > 1]
    if collisions:
        evidence = "; ".join(", ".join(
            f"{name} ({path or 'path unknown'})" for name, path in rows
        ) for rows in collisions)
        raise ValueError(f"Project file migration requires unique filenames. Conflicting records: {evidence}")
    return legacy_keys


def migrate_project_file_keys(connection):
    if not check_file_name_collisions(connection):
        return
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(project_files)")}
    description = "description" if "description" in columns else "NULL"
    required_attachments_json = "required_attachments_json" if "required_attachments_json" in columns else "'[]'"
    notes = "notes" if "notes" in columns else "NULL"
    for view in ("_scene_records", "_phase_records", "_component_records"):
        connection.execute(f"DROP VIEW IF EXISTS {view}")
    for trigger in ("phase_file_legacy_insert", "phase_file_legacy_update"):
        connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")

    for table in ("scenes", "generation_phases"):
        connection.execute(f"ALTER TABLE {table} ADD COLUMN file_name TEXT REFERENCES project_files(file_name) ON DELETE RESTRICT")
        connection.execute(f"""UPDATE {table} SET file_name=(
            SELECT file_name FROM project_files f WHERE f.file_id={table}.project_file_id)""")
        if connection.execute(f"SELECT 1 FROM {table} WHERE project_file_id IS NOT NULL AND file_name IS NULL LIMIT 1").fetchone():
            raise ValueError(f"An unrecognized project file in {table} prevents a lossless migration.")
        connection.execute(f"ALTER TABLE {table} DROP COLUMN project_file_id")

    _replace(connection, "project_files", """
        file_name TEXT PRIMARY KEY NOT NULL COLLATE NOCASE CHECK(length(trim(file_name))>0 AND file_name NOT IN ('.','..')
            AND instr(file_name,'/')=0 AND instr(file_name,char(92))=0 AND instr(file_name,':')=0),
        file_id TEXT UNIQUE,
        description TEXT,
        registered INTEGER NOT NULL CHECK(registered IN (0,1)),
        required_attachments_json TEXT NOT NULL DEFAULT '[]',
        notes TEXT
    """, f"SELECT file_name,COALESCE(NULLIF(trim(file_id),''),lower(hex(randomblob(16)))),{description},1,{required_attachments_json},{notes} FROM project_files", before_drop=lambda: _copy_relations(connection))
    initialize_file_views(connection)


def _replace(connection, name, definition, select, *, before_drop=None):
    expected = connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
    connection.execute(f"CREATE TABLE _new{name}({definition})")
    copied = connection.execute(f"INSERT INTO _new{name} {select}").rowcount
    if copied != expected:
        raise ValueError(f"Missing project file references in {name} prevent a lossless migration.")
    if before_drop is not None:
        before_drop()
    connection.execute(f"DROP TABLE {name}")
    connection.execute(f"ALTER TABLE _new{name} RENAME TO {name}")


def _copy_relations(connection):
    _replace(connection, "_project_file_locations", """
        file_name TEXT PRIMARY KEY NOT NULL REFERENCES project_files(file_name) ON DELETE RESTRICT,
        model_path TEXT NOT NULL UNIQUE
    """, """SELECT f.file_name,l.model_path FROM _project_file_locations l JOIN project_files f ON f.file_id=l.file_id""")
    _replace(connection, "generation_phase_files", """
        phase_id TEXT NOT NULL REFERENCES generation_phases(phase_id) ON DELETE CASCADE,
        file_name TEXT NOT NULL REFERENCES project_files(file_name) ON DELETE RESTRICT,
        position INTEGER NOT NULL CHECK(position>=0),
        PRIMARY KEY(phase_id,file_name), UNIQUE(phase_id,position)
    """, """SELECT r.phase_id,f.file_name,r.position FROM generation_phase_files r JOIN project_files f ON f.file_id=r.file_id""")
    migrate_scene_file_keys(connection, _replace)
