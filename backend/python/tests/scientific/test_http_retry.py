"""Live-source checks try again after server and connection failures, and never hide a real error."""
import io
import urllib.error
from unittest.mock import patch

import pytest

from scripts.http_retry import read_text


def _error(code):
    return urllib.error.HTTPError("http://x", code, "", {}, io.BytesIO())


def _read(replies):
    with patch("urllib.request.urlopen", side_effect=replies) as call:
        try:
            return read_text("http://x", {}, 1, sleep=lambda s: None), call.call_count
        except OSError as err:
            return err, call.call_count


def test_recovers_after_server_and_connection_failures():
    assert _read([_error(500), TimeoutError("slow"), io.BytesIO(b"ok")]) == ("ok", 3)


@pytest.mark.parametrize("replies,tries", [([_error(404)], 1), ([_error(503)] * 3, 3), ([TimeoutError()] * 3, 3)])
def test_real_failures_still_fail(replies, tries):
    result, count = _read(replies)
    assert isinstance(result, OSError) and count == tries
