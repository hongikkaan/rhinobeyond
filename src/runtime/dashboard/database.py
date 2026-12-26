"""Schema-driven SQLite reads with bounded queries and no application migrations."""

from __future__ import annotations

import math
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

MAX_COLUMNS = 128
CELL_LIMIT = 8192
FILTER_PAGE = 100


def identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class SchemaInfo:
    """Metadata shared only by readers of the same short transaction."""

    def __init__(self, db):
        self.db = db
        self.entries = {row[1]: (row[2], row[3]) for row in db.execute("PRAGMA table_list") if row[0] == "main"}
        self._columns = {}

    @staticmethod
    def read_columns(db, name):
        return [dict(zip(("index", "name", "type", "not_null", "default", "pk", "hidden"), row))
                for row in db.execute("SELECT * FROM pragma_table_xinfo(?)", (name,))]

    def columns(self, name):
        if name not in self._columns:
            self._columns[name] = self.read_columns(self.db, name)
        return self._columns[name]


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve(strict=True)
        if not self.path.is_file():
            raise ValueError("SQLite DB 파일을 선택해 주세요.")
        with self.connect() as db:
            db.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchall()

    @contextmanager
    def connect(self):
        # Do not use RhinoBeyondStore: constructing it runs migrations and enables WAL.
        # mode=ro also includes committed WAL data; immutable=1 would miss it.
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0.3)
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            deadline = time.monotonic() + 2.0
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            db.execute("BEGIN")
            yield db
        finally:
            db.close()

    @staticmethod
    def _relations(db, name):
        return [dict(zip(("id", "sequence", "target", "from", "to", "on_update", "on_delete", "match"), row))
                for row in db.execute("SELECT * FROM pragma_foreign_key_list(?)", (name,))]

    def _table(self, db, name, schema=None):
        result = db.execute("SELECT type, sql FROM sqlite_schema WHERE name=? AND type IN ('table','view')", (name,)).fetchone()
        if not result:
            raise ValueError("테이블이 없거나 구조가 바뀌었습니다. 구조 새로고침을 눌러 주세요.")
        return {"name": name, "type": result[0], "sql": result[1],
                "columns": schema.columns(name) if schema else SchemaInfo.read_columns(db, name), "relations": self._relations(db, name)}

    def schema(self):
        with self.connect() as db:
            schema = SchemaInfo(db)
            tables = []
            for name, kind, sql in db.execute("SELECT name,type,sql FROM sqlite_schema WHERE type IN ('table','view') ORDER BY name COLLATE NOCASE"):
                storage_kind, column_count = schema.entries.get(name, (kind, None))
                if kind == "view" and column_count == 0:
                    # SQLite lists orphaned views but cannot resolve their columns.
                    table = {"name": name, "type": kind, "sql": sql, "columns": [], "relations": [], "readable": False}
                else:
                    table = self._table(db, name, schema)
                table["kind"] = storage_kind
                table["internal"] = name.startswith("sqlite_") or table["kind"] == "shadow"
                tables.append(table)
            parent = self.path.parent.parent if self.path.parent.name.lower() in {".rhinobeyond", ".almond"} else self.path.parent
            from .domain_views import DomainViews
            from .display import browser_display
            return {"path": str(self.path), "name": self.path.name, "project": parent.name, "bytes": self.path.stat().st_size,
                    "schema_version": db.execute("PRAGMA schema_version").fetchone()[0],
                    "tables": tables, "read_only": True, "domain_views": DomainViews(db, schema).capabilities(),
                    "display": browser_display()}

    def domain_page(self, kind, **options):
        from .domain_views import DomainViews
        with self.connect() as db:
            return DomainViews(db).page(kind, **options)

    def domain_detail(self, kind, key, parent="", version_no=None):
        from .domain_views import DomainViews
        with self.connect() as db:
            return DomainViews(db).detail(kind, key, parent, version_no)

    def domain_options(self, **options):
        from .domain_views import DomainViews
        with self.connect() as db:
            return DomainViews(db).options(**options)

    @staticmethod
    def _selection(columns, cell_limit=CELL_LIMIT):
        expressions = []
        for col in columns:
            quoted = identifier(col["name"])
            # Bound TEXT/BLOB before crossing the SQLite/Python boundary.
            expressions.extend([
                f"CASE WHEN typeof({quoted}) IN ('text','blob') THEN substr({quoted},1,{cell_limit}) ELSE {quoted} END",
                f"CASE WHEN typeof({quoted}) IN ('text','blob') THEN length({quoted}) ELSE NULL END",
            ])
        return ", ".join(expressions)

    @staticmethod
    def _cells(record, cell_limit=CELL_LIMIT):
        cells = []
        for index in range(0, len(record), 2):
            value, length = record[index:index + 2]
            if isinstance(value, bytes):
                cells.append({"kind": "blob", "bytes": length, "hex": value[:32].hex()})
            elif isinstance(value, str) and length > cell_limit:
                cells.append({"kind": "text", "value": value, "characters": length, "truncated": True})
            elif isinstance(value, int) and abs(value) > 2**53 - 1:
                cells.append({"kind": "integer", "value": str(value)})
            elif isinstance(value, float) and not math.isfinite(value):
                cells.append({"kind": "number", "value": str(value)})
            else:
                cells.append(value)
        return cells

    @staticmethod
    def _filter_where(names, filters):
        if not isinstance(filters, dict) or len(filters) > MAX_COLUMNS:
            raise ValueError("열 필터가 올바르지 않습니다.")
        clauses, params = [], []
        for name, selected in filters.items():
            if name not in names or not isinstance(selected, dict):
                raise ValueError("필터할 열이 없습니다. 구조 새로고침을 눌러 주세요.")
            kind, value = selected.get("type"), selected.get("value")
            if kind not in ("null", "text", "integer", "real"):
                raise ValueError("필터 값의 자료형이 올바르지 않습니다.")
            if kind == "null":
                clauses.append(f"{identifier(name)} IS NULL")
            elif isinstance(value, str) and len(value) <= CELL_LIMIT:
                clauses.append(f"(typeof({identifier(name)})=? AND CAST({identifier(name)} AS TEXT) COLLATE BINARY=?)")
                params.extend((kind, value))
            else:
                raise ValueError("필터 값이 너무 길거나 올바르지 않습니다.")
        return clauses, params

    @staticmethod
    def _values(db, name, column, offset=0):
        quoted = identifier(column)
        too_long = db.execute(
            f"SELECT 1 FROM {identifier(name)} WHERE typeof({quoted})='blob' "
            f"OR length(CAST({quoted} AS TEXT))>100 LIMIT 1").fetchone()
        if too_long:
            return None
        records = db.execute(
            f"SELECT DISTINCT typeof({quoted}), CAST({quoted} AS TEXT) COLLATE BINARY AS value "
            f"FROM {identifier(name)} ORDER BY 1,2 LIMIT ? OFFSET ?", (FILTER_PAGE + 1, offset)).fetchall()
        return {"values": [{"type": kind, "value": value} for kind, value in records[:FILTER_PAGE]],
                "has_more": len(records) > FILTER_PAGE, "offset": offset}

    def filter_options(self, name, *, column=None, offset=0):
        if not 0 <= offset <= 1_000_000:
            raise ValueError("조회 범위를 초과했습니다.")
        with self.connect() as db:
            columns = [c["name"] for c in self._table(db, name)["columns"] if c["hidden"] != 1][:MAX_COLUMNS]
            if column is not None:
                if column not in columns:
                    raise ValueError("필터할 열이 없습니다.")
                return self._values(db, name, column, offset)
            # Check the whole column, including values outside the visible page/sample.
            return {col: options for col in columns if (options := self._values(db, name, col)) is not None}

    def rows(self, name, *, offset=0, limit=50, search="", sort="", descending=False, filters=None):
        if not 0 <= offset <= 1_000_000 or not 1 <= limit <= 100 or len(search) > 200:
            raise ValueError("조회 범위를 초과했습니다.")
        with self.connect() as db:
            table = self._table(db, name)
            columns = [c for c in table["columns"] if c["hidden"] != 1][:MAX_COLUMNS]
            if not columns:
                raise ValueError("표시할 열이 없습니다.")
            names = [c["name"] for c in columns]
            if sort and sort not in names:
                raise ValueError("정렬할 열이 없습니다. 구조 새로고침을 눌러 주세요.")
            clauses, params = self._filter_where(names, {} if filters is None else filters)
            if search:
                escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                clauses.append("(" + " OR ".join(
                    f"(typeof({identifier(c)}) != 'blob' AND CAST({identifier(c)} AS TEXT) LIKE ? ESCAPE '\\')" for c in names) + ")")
                params.extend(["%" + escaped + "%"] * len(names))
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            order = ""
            if sort:
                order = f" ORDER BY {identifier(sort)} {'DESC' if descending else 'ASC'}"
            else:
                primary = sorted((c for c in columns if c["pk"]), key=lambda c: c["pk"])
                if primary:
                    order = " ORDER BY " + ", ".join(identifier(c["name"]) for c in primary)
            records = db.execute(f"SELECT {self._selection(columns)} FROM {identifier(name)}{where}{order} LIMIT ? OFFSET ?",
                                 (*params, limit + 1, offset)).fetchall()
            return {"table": name, "columns": columns, "rows": [self._cells(row) for row in records[:limit]],
                    "offset": offset, "limit": limit, "has_more": len(records) > limit,
                    "omitted_columns": len([c for c in table["columns"] if c["hidden"] != 1]) - len(columns)}
