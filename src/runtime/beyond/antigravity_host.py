"""Antigravity stdio wrapper for the shared beyond MCP host."""
from __future__ import annotations

import os
from pathlib import Path
import sys


def _isolate_foreign_pythonpath() -> None:
    """Drop foreign PYTHONPATH entries (e.g. Hermes Python 3.14) before importing runtime deps."""
    raw = os.environ.get("PYTHONPATH")
    if not raw:
        return
    repo_root = Path(__file__).resolve().parents[3]
    allowed_roots = [
        repo_root.resolve(),
        Path(sys.prefix).resolve(),
        Path(sys.base_prefix).resolve(),
    ]
    def _is_allowed(entry: str) -> bool:
        try:
            resolved = Path(entry).resolve()
        except OSError:
            return False
        return any(resolved == root or resolved.is_relative_to(root) for root in allowed_roots)
    foreign_norm = {
        os.path.normcase(os.path.abspath(part))
        for part in raw.split(os.pathsep)
        if part and not _is_allowed(part)
    }
    kept_env = [part for part in raw.split(os.pathsep) if part and _is_allowed(part)]
    if kept_env:
        os.environ["PYTHONPATH"] = os.pathsep.join(kept_env)
    else:
        os.environ.pop("PYTHONPATH", None)
    if foreign_norm:
        sys.path[:] = [
            p for p in sys.path
            if not p or os.path.normcase(os.path.abspath(p)) not in foreign_norm
        ]


_isolate_foreign_pythonpath()
sys.dont_write_bytecode = True
from beyond_host import DATA, RESPONSE_INCLUDE_TEXT, main as _main, run as _run, serve as _serve

RESPONSE_MODE = RESPONSE_INCLUDE_TEXT


async def serve(catalog: dict, data: Path = DATA):
    await _serve(catalog, data=data, response_mode=RESPONSE_MODE)


def main(data: Path = DATA):
    _main(data=data, response_mode=RESPONSE_MODE)


def run():
    _run(response_mode=RESPONSE_MODE)


if __name__ == "__main__":
    run()
