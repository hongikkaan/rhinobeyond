"""Read persisted Plan Version evidence using the Dashboard's existing read transaction."""
import json

from .database import CELL_LIMIT, MAX_COLUMNS, Database
from .plan_fields import saved_version_fields


def version_numbers(view, plan, limit):
    sources = []
    for table in ("plan_versions", "plan_revisions"):
        if view.has(table, "plan_id", "version_no"):
            sources.append(
                f"SELECT version_no FROM {table} WHERE plan_id=? AND typeof(version_no)='integer' "
                "AND version_no BETWEEN 1 AND 9007199254740991"
            )
    current = plan.get("version_no")
    numbers = set()
    if sources:
        query = " UNION ".join(sources) + " ORDER BY version_no DESC LIMIT ?"
        rows = view.db.execute(query, [plan["plan_id"]] * len(sources) + [limit + 1]).fetchall()
        if len(rows) > limit:
            view.notes.append(f"버전 목록은 최근 {limit}개까지 표시합니다.")
        numbers.update(row[0] for row in rows[:limit])
    if type(current) is int and current >= 1:
        numbers.add(current)
    return sorted(numbers)


def version_row(view, plan_id, number):
    if number is None:
        return {}
    if view.has("plan_versions", "plan_id", "version_no"):
        rows = view.rows("plan_versions", "plan_id=? AND version_no=?", (plan_id, number), limit=1)
        if rows:
            return rows[0]
    return {}


def current_snapshot(view, plan, version=None):
    if not view.has("plan_revisions", "plan_id", "version_no", "revision", "snapshot_json"):
        return {}
    plan_id = plan["plan_id"]
    number = plan.get("version_no")
    revision = (version or {}).get("revision") if version else plan.get("revision")
    if revision is None or number is None:
        return {}
    return _snapshot_plan(view, plan_id, number, revision)


JSON_FIELD = """substr(f.key,1,200), f.type,
                CASE WHEN f.type IN ('text','array','object') THEN substr(f.value,1,?) ELSE f.value END,
                CASE WHEN f.type IN ('text','array','object') THEN length(f.value) END"""
REVISION = """SELECT snapshot_json FROM plan_revisions
              WHERE plan_id=? AND version_no=? AND revision=?"""
_PLAN_FIELD_CAP = "WHERE f.key NOT IN ('read_only','operation') LIMIT ?"


def snapshot_field(kind, raw, length):
    if kind in ("true", "false"):
        return kind == "true"
    value = Database._cells((raw, length))[0]
    if isinstance(value, str) and kind in ("array", "object"):
        return json.loads(value)
    return value


def _snapshot_plan(view, plan_id, number, revision):
    args = (plan_id, number, revision)
    valid = view.db.execute(
        f"""WITH src(doc) AS ({REVISION})
        SELECT CASE WHEN json_valid(doc) THEN json_extract(doc,'$.plan_id')=?
               AND coalesce(json_extract(doc,'$.version_no'),?)=?
               AND coalesce(json_extract(doc,'$.revision'),?)=? END FROM src""",
        (*args, plan_id, number, number, revision, revision),
    ).fetchone()
    if not valid or not valid[0]:
        return {}
    fields = view.db.execute(
        f"""WITH src(doc) AS ({REVISION})
        SELECT {JSON_FIELD} FROM src, json_each(doc) f {_PLAN_FIELD_CAP}""",
        (*args, CELL_LIMIT, MAX_COLUMNS),
    )
    return {key: snapshot_field(kind, value, length) for key, kind, value, length in fields}


def read_history(view, plan_id, number):
    """Read the last revision of this Version or the surviving Version row."""
    plan = {}
    revision = None
    complete = False
    if view.has("plan_revisions", "plan_id", "version_no", "revision", "snapshot_json"):
        row = view.db.execute(
            """SELECT revision FROM plan_revisions
               WHERE plan_id=? AND version_no=? ORDER BY revision DESC LIMIT 1""",
            (plan_id, number),
        ).fetchone()
        if row:
            revision = row[0]
            plan = _snapshot_plan(view, plan_id, number, revision)
            complete = "goal" in plan and "status" in plan
            if not complete:
                view.notes.append("해당 revision의 전체 기록을 읽을 수 없어 남아 있는 버전 자료를 표시합니다.")

    version = version_row(view, plan_id, number)
    plan = saved_version_fields(version, plan)
    if revision is None and version.get("revision") is not None:
        revision = version["revision"]
    plan.update(plan_id=plan_id, version_no=number, revision=revision)
    return plan, complete
