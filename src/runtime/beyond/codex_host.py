"""Codex stdio wrapper for the shared beyond MCP host."""
from __future__ import annotations

from pathlib import Path
import sys

sys.dont_write_bytecode = True
from beyond_host import DATA, RESPONSE_STRUCTURED_ONLY, main as _main, run as _run, serve as _serve

RESPONSE_MODE = RESPONSE_STRUCTURED_ONLY


async def serve(catalog: dict, data: Path = DATA):
    await _serve(catalog, data=data, response_mode=RESPONSE_MODE)


def main(data: Path = DATA):
    _main(data=data, response_mode=RESPONSE_MODE)


def run():
    _run(response_mode=RESPONSE_MODE)


if __name__ == "__main__":
    run()
