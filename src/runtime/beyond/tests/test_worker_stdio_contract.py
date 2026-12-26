import asyncio
from pathlib import Path
import sys
from uuid import uuid4

import pytest

import beyond_host
import host_runtime
from beyond_host import Worker
from fixtures import worker_stdio


def test_edited_contract_or_worker_source_blocks_connection(monkeypatch):
    catalog = host_runtime.load_catalog()
    read_bytes = Path.read_bytes
    for source in (host_runtime.CHECKOUT / "TOOL-DECLARATIONS-CURRENT.md",
                   host_runtime.DOCUMENT_RUNTIME / "metadata_io.py",
                   host_runtime.DOCUMENT_RUNTIME / "retained_records.py",
                   host_runtime.DOCUMENT_RUNTIME / "operation_record.py"):
        # Simulate one edit after startup without touching another worker's checkout.
        with monkeypatch.context() as patch:
            revised = read_bytes(source) + b"\n# Changed after startup.\n"
            patch.setattr(Path, "read_bytes", lambda path: revised if path == source else read_bytes(path))
            with pytest.raises(RuntimeError) as changed_exc:
                host_runtime.check_contract(catalog)
            assert f"Tool source {source.name} changed" in str(changed_exc.value)
            assert "Do not bypass via ad-hoc subprocess or shell scripts; start a new client session before connecting." in str(changed_exc.value)

    stale_catalog = {**catalog, "sources": {k: v for k, v in catalog["sources"].items() if k != "tool_declarations"}}
    with pytest.raises(RuntimeError, match="Tool source inventory changed") as inventory_exc:
        host_runtime.check_contract(stale_catalog)
    assert "Do not bypass via ad-hoc subprocess or shell scripts; start a new client session before connecting." in str(inventory_exc.value)

    sources = catalog["sources"]
    assert "package/context/about-rhino.md" in sources
    assert "package/script/RHINOCODE-INSTRUCTIONS.md" in sources
    assert not any("context/guides/" in key or "rhino3d-scripts/" in key for key in sources)


def test_worker_verifies_contract_and_forwards_call_identity(monkeypatch):
    async def scenario():
        parameters = beyond_host.StdioServerParameters
        worker_mode = "compatible"

        monkeypatch.setenv("RHINOBEYOND_SESSION_TOKEN", "dedicated")
        monkeypatch.setenv("RHINOBEYOND_SESSION_FOLDER", "dedicated")

        def launch(**settings):
            env = settings["env"]
            assert "RHINOBEYOND_SESSION_TOKEN" not in env and "RHINOBEYOND_SESSION_FOLDER" not in env
            assert env["RHINOBEYOND_WORKER_SESSION_TOKEN"] == token
            assert env["RHINOBEYOND_WORKER_CATALOG_ID"] == host_runtime.catalog_identity(catalog)
            return parameters(
                **{**settings, "command": sys.executable,
                   "args": ["-B", "-u", worker_stdio.__file__, worker_mode]},
            )

        monkeypatch.setattr(beyond_host, "StdioServerParameters", launch)
        token, connection_id, caller = uuid4().hex, uuid4().hex, uuid4().hex
        binding = {"token": token, "ready_path": "offline-ready.json", "port": 1}
        catalog = {"tools": [{"name": worker_stdio.TOOL, "inputSchema": worker_stdio.INPUT}]}
        worker = Worker(binding, connection_id, catalog)
        try:
            await worker.start()
            result = await worker.call(
                worker_stdio.TOOL, {"code": "result = 42"}, caller_request_id=caller,
            )
            assert not result.is_error
            assert result.structured_content == {"code": "result = 42", "caller": caller, "token": token}
        finally:
            await worker.close()

        worker_mode = "changed"
        incompatible = Worker(binding, connection_id, catalog)
        try:
            with pytest.raises((RuntimeError, ExceptionGroup)) as blocked:
                await incompatible.start()
            if isinstance(blocked.value, ExceptionGroup):
                assert blocked.group_contains(RuntimeError, match="tool schemas changed")
            else:
                assert "tool schemas changed" in str(blocked.value)
        finally:
            await incompatible.close()

    asyncio.run(asyncio.wait_for(scenario(), 20))
