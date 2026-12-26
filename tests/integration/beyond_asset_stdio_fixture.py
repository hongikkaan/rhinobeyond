"""Route a real beyond stdio client to the bound worker with a simulated Rhino."""

import asyncio
import os
from pathlib import Path
import sys

import mcp_types as types

import beyond_host
from render_tool_declarations import ROOT, open_stdio, stdio_parameters

sys.path.insert(0, str(ROOT / "src/runtime/beyond/tests"))
import offline_rhino


class PendingRhino(offline_rhino.OfflineRhino):
    async def request(self, action, **fields):
        if action == "describe":
            # Hold attach before the broker knows the document path.
            (self.model.parent / "describing").touch()
            async with asyncio.timeout(30):
                while not (self.model.parent / "resume").exists():
                    await asyncio.sleep(0.02)
        return await super().request(action, **fields)


async def run(root, *, targets=None):
    terminal = stdio_parameters("terminal", root / "worker")
    if targets is None:
        targets = [offline_rhino.OfflineRhino(root / "host-model", "asset-fixture", pid=2999952)]
        for name, value in (terminal.env or {}).items():
            if name.startswith("RHINO_MCP_"):
                os.environ[name] = value

    async with open_stdio(terminal) as (worker_client, _):
        class StdioWorker(offline_rhino.WorkerDouble):
            async def call(self, name, arguments, *, caller_request_id=None):
                if (root / "wait-for-progress").exists():
                    async with asyncio.timeout(5):
                        while not (root / "progress-received").exists():
                            await asyncio.sleep(0.02)
                result = await worker_client.call_tool(name, arguments)
                return types.CallToolResult.model_validate(result.model_dump(mode="json"))

        beyond_host.WAIT_INTERVAL = 0.05
        offline_rhino.WorkerDouble = StdioWorker
        catalog = offline_rhino.CATALOG = await asyncio.to_thread(beyond_host.load_catalog)
        async with offline_rhino.broker_for(root / "host", targets) as broker:
            adapter = beyond_host.SessionAdapter
            beyond_host.SessionAdapter = lambda catalog, data: adapter(
                catalog, data, broker_factory=lambda *_args, **_kwargs: broker,
            )
            await beyond_host.serve(catalog, root / "host")


if __name__ == "__main__":
    root = Path(os.environ["RHINOBEYOND_TEST_ROOT"])
    pending = None
    if "--gate-describe" in sys.argv[1:]:
        pending = [PendingRhino(root / f"p{i}", f"fixture-{i}", pid=2999952 + i) for i in (1, 2)]
    asyncio.run(run(root, targets=pending))
