"""Offline integration fixtures for the public stdio routes and archive host."""
from contextlib import asynccontextmanager
import os
from pathlib import Path

import pytest

from integration.render_tool_declarations import open_stdio, stdio_parameters


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    if any(item.get_closest_marker("archive_host") for item in items):
        host = Path(os.environ.get("ALMOND_ARCHIVE_TEST_HOST", ""))
        if not host.is_absolute() or not host.is_file():
            raise pytest.UsageError("ArchiveHost is required. Run tests/run_tests.ps1 -Development; supply -DotNet if necessary.")


@pytest.fixture
def bound_stdio(tmp_path, route):
    @asynccontextmanager
    async def connect():
        async with open_stdio(stdio_parameters(route, tmp_path)) as (client, _):
            connection = {}
            if route == "beyond_asset_fixture":
                listed = await client.call_tool("connect_01-list_up", {})
                assert not listed.is_error, listed.content
                target, = listed.structured_content["targets"]
                attached = await client.call_tool("connect_02-session", {
                    "host_id": target["host_id"], "model_path": target["model_path"],
                })
                assert not attached.is_error, attached.content
                connection = {"connection_id": attached.structured_content["connection_id"]}
            yield client, connection

    return connect
