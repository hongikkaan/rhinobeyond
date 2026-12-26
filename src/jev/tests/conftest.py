"""Keep standalone review tests offline, including child CLI and stdio processes."""
from unittest.mock import Mock

import pytest

from rhinobeyond.judge import opengateway_decisions as decisions


@pytest.fixture(autouse=True)
def no_gateway(monkeypatch, tmp_path):
    monkeypatch.setenv("RHINOBEYOND_TEST_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_JUDGE_ALLOW_SEND", "0")
    token = Mock(side_effect=AssertionError("unexpected token lookup"))
    https = Mock(side_effect=AssertionError("unexpected HTTPS connection"))
    monkeypatch.setattr(decisions, "_token", token)
    monkeypatch.setattr(decisions.http.client, "HTTPSConnection", https)
    yield
    token.assert_not_called()
    https.assert_not_called()
