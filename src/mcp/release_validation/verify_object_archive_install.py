"""Run with a clean wheel-installed Python from outside the source checkout.

This deliberately uses an isolated data directory under the test environment;
it does not change an active MCP installation or contact Rhino.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import threading
import urllib.request

for key in list(os.environ):
    if key.startswith("RHINO_MCP_") or key == "PYTHONPATH":
        os.environ.pop(key)
os.environ["LOCALAPPDATA"] = str(Path(sys.prefix) / "fresh-data")
os.environ["FASTMCP_CHECK_FOR_UPDATES"] = "off"

import rhinobeyond
from rhinobeyond.asset.asset_repository import AssetRepository, create_server
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

assert Path(rhinobeyond.__file__).is_relative_to(Path(sys.prefix)), "Must use an installed wheel"
repository = AssetRepository()
catalogue = repository.catalogue()
assert catalogue["counts"]["assets"] == 57
assert sum(a["source_available"] for a in catalogue["assets"]) == 50
server = create_server(0, repository)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    for route in ["/", "/app.js", "/karamba.js", "/karamba-help.js", "/panel-theme.js", "/panel.css", "/analysis-view.mjs", "/vendor/model-viewer.min.js",
                  "/api/catalogue", repository.records["gen-office-chair-1"]["source_file"]]:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}{route}") as response:
            assert response.status == 200 and response.read()
finally:
    server.shutdown()
    server.server_close()
    thread.join()


async def main():
    transport = StdioTransport(command=sys.executable, args=["-m", "rhinobeyond.cli", "serve"],
                               env=dict(os.environ), cwd=str(Path(sys.prefix)))
    async with Client(transport, timeout=60) as client:
        tools = await client.list_tools()
        assert "analysis_02-validate_structure" in {t.name for t in tools}
        assert not any("ikea" in t.name.lower() for t in tools)
        result = await client.call_tool("asset_00-search_list", {"query": "gen-office-chair-1"})
        payload = result.structured_content
        assert payload["total"] == 1, payload
        row, = payload["assets"]
        result = await client.call_tool("asset_01-get", {"name": row["name"]})
        asset = result.structured_content["asset"]
        assert asset["asset_dimension"] == "3d" and asset["source_only"]
        record = json.loads((await client.read_resource(f"rhinobeyond://repository/{asset['asset_id']}"))[0].text)
        assert record["source_only"] and not record["drawing_ready"]
        assert len(record["local_files"]) == 18
        assert record["provenance"]["recorded_generation"]["mesh_task_id"]
        assert all(Path(p).is_file() for p in record["local_files"].values())
        result = await client.call_tool("asset_00-search_list", {"query": "organic-2026-09"})
        organic = result.structured_content
        assert organic["total"] == 3
        for row in organic["assets"]:
            result = await client.call_tool("asset_01-get", {"name": row["name"]})
            asset = result.structured_content["asset"]
            detail = json.loads((await client.read_resource(f"rhinobeyond://repository/{asset['asset_id']}"))[0].text)
            assert detail["generation_image"] in detail["local_files"]
            assert detail["metadata"]["triangle_count"] >= 70000
            assert all(Path(p).is_file() for p in detail["local_files"].values())
        return {"version":rhinobeyond.__version__, "mcp_tools":len(tools),
                "object_archive":catalogue["counts"], "fresh_install_available":50,
                "optional_elements_uninstalled":7, "installed_http":"passed",
                "installed_mcp_search_resource":"passed", "installed_path":rhinobeyond.__file__}


if __name__ == "__main__":
    result = asyncio.run(main())
    print(json.dumps(result, indent=2))
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
