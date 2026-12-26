"""Offline integration fixtures for the public stdio routes and archive host."""
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path

import pytest

from integration.render_tool_declarations import SCHEMA_BASELINE, open_stdio, stdio_parameters


@pytest.fixture
def standalone_tool_names():
    # Both source and wheel expose the common catalog minus bound-only tools.
    bound_only = {
        "context_04-get_project_info", "context_05-upsert_project_file", "context_06-attach_references",
        "plan_03-set_working", "plan_09-rename_artifact_folder",
        "script_01-run_project_python", "script_03-get_execution",
    }
    terminal = set(json.loads(SCHEMA_BASELINE.read_text(encoding="utf-8")))
    assert bound_only <= terminal
    return terminal - bound_only


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    if any(item.get_closest_marker("archive_host") for item in items):
        host = Path(os.environ.get("RHINOBEYOND_ARCHIVE_TEST_HOST", ""))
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
