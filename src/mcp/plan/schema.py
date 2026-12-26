"""Controlled workflow vocabulary and schema initialization helpers."""
from __future__ import annotations

from datetime import datetime

STATUSES = ('pending', 'running', 'completed', 'failed', 'blocked', 'paused')


def default_plan_title(text: str) -> str:
    """Give records a readable label from goal or grounding text."""
    first_line = next((line.strip() for line in (text or "").splitlines() if line.strip()), "Untitled Plan")
    first_line = ' '.join(first_line.split())
    return first_line if len(first_line) <= 80 else first_line[:79].rstrip() + '…'


def same_kind_ids(values, kind: str) -> list[str]:
    if (not isinstance(values, list) or any(not isinstance(value, str)
            or not value.startswith(kind + '_') or not value[len(kind) + 1:].strip() for value in values)):
        raise ValueError(f"depends_on must contain only {kind}_ IDs.")
    # These describe relationships; existence, cycles and execution are not gates.
    return list(values)


def previous_reference(value: str | None, kind: str) -> str | None:
    """Record one same-kind predecessor without turning it into an execution gate."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not value.startswith(kind + '_') or not value[len(kind) + 1:].strip():
        raise ValueError(f"previous_id must be a {kind}_ ID or an empty string to clear it.")
    return value


def initialize_workflow(connection):
    allowed = ','.join(repr(s) for s in STATUSES)
    connection.execute(f'CREATE TABLE IF NOT EXISTS workflow_statuses(status TEXT PRIMARY KEY CHECK(status IN ({allowed})))')
    connection.executemany('INSERT OR IGNORE INTO workflow_statuses VALUES(?)', [(s,) for s in STATUSES])
    columns = {r['name'] for r in connection.execute('PRAGMA table_info(generation_phases)')}
    if 'status' not in columns:
        connection.execute(
            "ALTER TABLE generation_phases ADD COLUMN status TEXT NOT NULL DEFAULT 'pending' "
            "REFERENCES workflow_statuses(status) ON DELETE RESTRICT"
        )


def initialize_minute_timestamps(connection):
    connection.execute('CREATE TABLE IF NOT EXISTS _schema_migrations(name TEXT PRIMARY KEY)')
    if connection.execute("SELECT 1 FROM _schema_migrations WHERE name='minute_timestamps'").fetchone():
        return
    for table in (
        'scenes', 'ontological_holons', 'generation_phases', 'generation_plans',
        'plan_versions', 'plan_revisions', 'scene_revisions',
    ):
        columns = {r['name'] for r in connection.execute(f'PRAGMA table_info({table})')}
        for column in ('created_at', 'updated_at'):
            if column not in columns:
                continue
            for row in connection.execute(f'SELECT DISTINCT {column} FROM {table}').fetchall():
                try:
                    value = datetime.fromisoformat(row[0]).isoformat(timespec='minutes')
                except (TypeError, ValueError):
                    continue
                if value != row[0]:
                    connection.execute(f'UPDATE {table} SET {column}=? WHERE {column}=?', (value, row[0]))
    connection.execute("INSERT INTO _schema_migrations VALUES('minute_timestamps')")
