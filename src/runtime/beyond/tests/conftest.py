"""Keep the SDK's `mcp` package distinct from RhinoBeyond's flat source tree."""
import mcp.client  # noqa: F401
import pytest


@pytest.fixture
def lose_worker_receipt(monkeypatch):
    def drop(worker):
        attempts = []

        async def lost(name, arguments):
            attempts.append((name, arguments))
            raise RuntimeError("Lost the worker receipt.")

        monkeypatch.setattr(worker, "call", lost)
        return attempts

    return drop
