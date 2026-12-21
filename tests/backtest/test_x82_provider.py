"""Math X r82: real kernel/HTTP vectors (source or installed)."""
import hashlib
import http.client
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread
from time import monotonic

import pytest

from math_backtest import provider as p
from market_compute_api import compute_batch

SOURCE = {"snapshot_sha256": "a" * 64, "as_of_ms": 7200000,
          "units": {"price": "quote/base", "volume": "base"}}
TOKEN = b"x" * 32
BUILD = "b" * 40


def raw(value):
    return json.dumps(value, separators=(",", ":")).encode()


def rows(*pairs):
    return [{"price": price, "volume": volume} for price, volume in pairs]


def profile(policy="sum", tie="default", close=None):
    return {"schema": "math.profile.poc.request.v1", "execution_authority": False,
            "source": SOURCE, "profile": rows(("101", "4"), ("100", "3"), ("100", "3")),
            "close": close, "tie_policy": tie, "duplicate_policy": policy}


def batch():
    return {"schema": "math.market.compute.v1", "execution_authority": False,
            "source": SOURCE, "operations": [{"operation": "volume_profile_poc",
            "input": {"profile": rows(("101", "4"), ("100", "4")), "close": None}}]}


@pytest.mark.parametrize("policy,expected", [("sum", "100"), ("max", "101")])
def test_duplicate_policy(policy, expected):
    value = p.dispatch("profile-poc", raw(profile(policy)))
    assert value["price"] == expected
    assert value["execution_authority"] is False


@pytest.mark.parametrize("tie,close,expected", [
    ("default", None, "100"), ("first_seen", None, "101"),
    ("default", "100.9", "101"), ("default", "100.5", "100")])
def test_tie_policy(tie, close, expected):
    request = profile("reject", tie, close)
    request["profile"] = rows(("101", "4"), ("100", "4"))
    assert p.dispatch("profile-poc", raw(request))["price"] == expected


def test_duplicate_reject():
    with pytest.raises(p.Refusal, match="DUPLICATE_PROFILE_PRICE"):
        p.dispatch("profile-poc", raw(profile("reject")))


def test_levels_excludes_incomplete_and_future():
    dto = {"schema": "math.market.levels.request.v1", "execution_authority": False,
           "source": SOURCE, "timeframe": "1h", "tick_size": 0, "max_levels": 20,
           "candles": [{"t": 0, "h": 3, "l": 1, "complete": True},
                       {"t": 3600000, "h": 100, "l": 0, "complete": False},
                       {"t": 7200000, "h": 200, "l": 0, "complete": True}]}
    value = p.dispatch("levels", raw(dto))
    assert value["abi"] == "math.market.levels.binary64.v1"
    assert {level["price"] for level in value["levels"]} == {1, 3}
    del dto["candles"][0]["complete"]
    with pytest.raises(p.Refusal, match="INVALID_FIELDS"):
        p.dispatch("levels", raw(dto))


@pytest.mark.parametrize("body", [b'{"x":1,"x":2}', b'{"x":NaN}',
                                  b'{"x":1e999}', b'{"x":"\xff"}'])
def test_invalid_json(body):
    with pytest.raises(p.Refusal, match="INVALID_JSON"):
        p.dispatch("capabilities", body)


def test_preserves_existing_batch_contract():
    request = batch()
    assert p.dispatch("compute", raw(request)) == compute_batch(request)


def test_deadline_before_spawn(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("child spawned after deadline")
    monkeypatch.setattr(p.subprocess, "run", forbidden)
    with pytest.raises(p.Refusal, match="DEADLINE_EXCEEDED"):
        p.run_worker("compute", raw(batch()), monotonic())


def test_child_timeout_maps_504(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])
    monkeypatch.setattr(p.subprocess, "run", timeout)
    with pytest.raises(p.Refusal) as exc:
        p.run_worker("compute", raw(batch()), monotonic() + 2)
    assert (exc.value.status, exc.value.code) == (504, "DEADLINE_EXCEEDED")


def test_real_http_auth_framing_and_kernel(monkeypatch):
    # Installed CI uses python -I, so it exercises the actual production child.
    # A source run exercises the same worker protocol in a child with explicit
    # source path; do not describe that run as installed qualification.
    if not sys.flags.isolated:
        root = str(Path(p.__file__).resolve().parents[1])
        real_run = subprocess.run
        def source_run(command, **kwargs):
            if command[1:4] == ["-I", "-m", "math_backtest.provider"]:
                command = [sys.executable, "-I", "-c",
                           "import sys,runpy;sys.path.insert(0," + repr(root)
                           + ");runpy.run_module('math_backtest.provider',run_name='__main__')",
                           *command[4:]]
            return real_run(command, **kwargs)
        monkeypatch.setattr(p.subprocess, "run", source_run)
    with p.ProviderServer(("127.0.0.1", 0), TOKEN, BUILD) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def post(path, body, token=TOKEN, extra=None):
                connection = http.client.HTTPConnection(*server.server_address, timeout=15)
                try:
                    headers = {"Content-Type": "application/json",
                               "Authorization": "Bearer " + token.decode()}
                    headers.update(extra or {})
                    connection.request("POST", path, body=body, headers=headers)
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()
            body = raw(batch())
            assert post("/math/v1/compute", body, b"z"*32)[0] == 401
            status, value = post("/math/v1/compute", body)
            assert status == 200
            assert value["build_id"] == BUILD
            assert value["request_sha256"] == hashlib.sha256(body).hexdigest()
            assert value["result"] == compute_batch(batch())
            assert post("/math/v1/capabilities", b'{"x":1,"x":2}')[0] == 400
            assert post("/math/v1/capabilities", b" " * 1025)[0] == 413
            assert post("/math/v1/capabilities", b"{}", extra={"Transfer-Encoding": "chunked"})[0] == 400
            status, value = post("/math/v1/profile-poc", raw(profile("sum")))
            assert status == 200 and value["result"]["price"] == "100"
            status, value = post("/math/v1/profile-poc", raw(profile("max")))
            assert status == 200 and value["result"]["price"] == "101"
            status, value = post("/math/v1/capabilities", b"{}")
            assert status == 200 and value["result"]["protocol"] == p.PROTOCOL
            assert "research" not in value["result"]["operations"]
            assert post("/math/v1/research", b"{}")[0] == 404
        finally:
            server.shutdown()
            thread.join(timeout=3)

def test_remote_cleartext_refused(tmp_path):
    token = tmp_path / "token"
    token.write_bytes(TOKEN)
    with pytest.raises(SystemExit) as exc:
        p.main(["--bind", "0.0.0.0", "--port", "0", "--build-id", BUILD,
                "--compute-token-file", str(token), "--allow-cleartext-loopback"])
    assert exc.value.code == 2


def test_overlong_credential_file_refused(tmp_path):
    token = tmp_path / "token"
    token.write_bytes(b"x" * 256 + b"\r\n" + b"unexpected")
    with pytest.raises(SystemExit) as exc:
        p.main(["--port", "0", "--build-id", BUILD,
                "--compute-token-file", str(token), "--allow-cleartext-loopback"])
    assert exc.value.code == 2


def test_nonfinite_worker_response_refused(monkeypatch):
    def invalid(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, stdout=b'{"ok":true,"value":1e999}')
    monkeypatch.setattr(p.subprocess, "run", invalid)
    with pytest.raises(p.Refusal) as exc:
        p.run_worker("compute", raw(batch()), monotonic() + 2)
    assert (exc.value.status, exc.value.code) == (503, "INVALID_WORKER_RESPONSE")
