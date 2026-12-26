"""One selection per server. Reads capture a reference, never a shared connection."""

from .database import Database


_UNSPECIFIED = object()


class SelectionChanged(Exception):
    pass


class Selection:
    def __init__(self, path, lock):
        self._current = Database(path) if path else None
        self._lock = lock

    def snapshot(self, expected_path=_UNSPECIFIED):
        current = self._current
        if current is None:
            raise ValueError("먼저 DB 파일을 선택해 주세요.")
        if expected_path is not _UNSPECIFIED and expected_path != str(current.path):
            raise SelectionChanged
        return current

    def schema(self):
        current = self._current
        return current.schema() if current else {"tables": [], "name": None}

    def choose(self, path, *, picker=None):
        # Serialize validation and publication with one-time launch authentication.
        with self._lock:
            if picker is not None:
                path = picker()
                if path is None:
                    return {"cancelled": True}
            if not isinstance(path, str) or not path.strip():
                raise ValueError("DB 파일을 선택해 주세요.")
            candidate = Database(path.strip().strip('"'))
            schema = candidate.schema()
            self._current = candidate
            return schema
