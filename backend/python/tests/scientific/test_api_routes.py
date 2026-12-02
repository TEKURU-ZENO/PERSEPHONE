"""
The compute runtime's route table and error rule: every route resolves to a real handler, a bad request is a 400
with its message, and an internal failure is a 500 that does not send exception text or code paths to the caller.
"""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from backend.python import app


def test_every_route_resolves_to_a_callable_handler():
    assert len(app.GET_ROUTES) >= 8 and len(app.POST_ROUTES) >= 45
    for path in app.GET_ROUTES:
        assert callable(app.resolve("GET", path)), path
    for path in app.POST_ROUTES:
        assert callable(app.resolve("POST", path)), path
    assert app.resolve("GET", "/no/such/route") is None
    assert app.resolve("POST", "/health") is None


def test_error_rule():
    def bad_input():
        raise ValueError("stage is required")

    def bug():
        raise TypeError("float() argument must be a string or a real number, not 'NoneType' at /secret/path.py")

    assert app.run_handler("t", lambda: {"ok": True}) == (200, {"ok": True})
    assert app.run_handler("t", bad_input) == (400, {"error": "stage is required"})
    status, body = app.run_handler("t", bug)
    assert status == 500
    assert "float()" not in body["error"] and "/secret" not in body["error"]
    assert body["reference"] in body["error"]


def test_cancer_detail_route_reads_parameters_from_the_path(monkeypatch):
    monkeypatch.setattr(app.R, "run_cancer_detail", staticmethod(lambda code: {"code": code}))
    handler = app.resolve("GET", "/tumor-intelligence/cancers/detail/BRCA%20X")
    assert app.run_handler("t", handler) == (200, {"code": "BRCA X"})
    assert app.run_handler("t", app.resolve("GET", "/tumor-intelligence/cancers/unknown"))[0] == 400


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.SCRHTTPRequestHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/api/v1/python"
    httpd.shutdown()


def request(url, body=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_http_statuses(server):
    assert request(f"{server}/health") == (200, {"status": "healthy", "runtime": app.RUNTIME, "version": app.VERSION})
    assert request(f"{server}/health?x=1")[0] == 200
    assert request(f"{server}/nope")[0] == 404
    assert request(f"{server}/nope", body={})[0] == 404
    assert request(f"{server}/simulation", raw=b"{not json")[0] == 400
    status, body = request(f"{server}/simulation", raw=b"[1, 2]")
    assert status == 400 and "JSON object" in body["error"]


def test_rl_policies_say_when_their_weights_are_untrained(tmp_path, monkeypatch):
    from backend.python.compute.optimization.inference.policy_loader import load_policy_regimen
    monkeypatch.setenv("PERSEPHONE_CHECKPOINT_DIR", str(tmp_path))
    policy = load_policy_regimen("dqn", "no-such-patient")
    assert policy.weights.startswith("untrained: no checkpoint named") and str(tmp_path) not in policy.weights
    assert load_policy_regimen("adaptive").weights == "rule-based, no learned weights"
