"""Reads a web page for the live-source checks, trying again when the connection or the server fails."""
import http.client
import time
import urllib.error
import urllib.request

TRY_AGAIN = {429, 500, 502, 503, 504}
WAITS = (3, 10)   # seconds before the second and third try


def read_text(url: str, headers: dict, timeout: int, sleep=time.sleep) -> str:
    """Page text. Server and connection failures get three tries; anything else, such as 404, fails at once."""
    for wait in (*WAITS, None):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            if err.code not in TRY_AGAIN or wait is None:
                raise
        except (OSError, http.client.HTTPException) as err:
            if wait is None:
                raise OSError(str(err)) from err
        sleep(wait)
