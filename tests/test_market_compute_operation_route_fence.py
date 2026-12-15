"""Operation routing regression: an advertised but unimplemented name fails closed."""
import unittest
from unittest.mock import patch

import market_compute_api as api


def request(operation):
    return {
        "schema": api.SCHEMA,
        "execution_authority": False,
        "source": {
            "snapshot_sha256": "0" * 64,
            "as_of_ms": 1,
            "units": {"price": "quote/base", "volume": "base"},
        },
        "operations": [{
            "operation": operation,
            "input": {"profile": [{"price": "100", "volume": "5"}], "close": None},
        }],
    }


class OperationRouteFenceTests(unittest.TestCase):
    def test_existing_poc_uses_real_kernel(self):
        result = api.compute_batch(request("volume_profile_poc"))
        self.assertEqual(result["results"], [
            {"operation": "volume_profile_poc", "unit": "quote/base", "value": "100"}
        ])
        self.assertFalse(result["execution_authority"])
        self.assertFalse(result["trading_authorized"])

    def test_advertised_operation_without_handler_fails_closed(self):
        name = "future_operation_without_handler"
        with patch.object(api, "ALGORITHMS", api.ALGORITHMS | {name}):
            with self.assertRaisesRegex(ValueError, "^UNKNOWN_OPERATION$"):
                api.compute_batch(request(name))

    def test_unimplemented_operation_never_calls_poc(self):
        name = "future_operation_without_handler"
        with patch.object(api, "ALGORITHMS", api.ALGORITHMS | {name}):
            with patch.object(api, "volume_profile_poc") as poc:
                with self.assertRaisesRegex(ValueError, "^UNKNOWN_OPERATION$"):
                    api.compute_batch(request(name))
                poc.assert_not_called()


    def test_public_roster_matches_real_routes_and_units(self):
        # Contract fixtures, not a second production registry.
        vectors = {
            "price_bucket": ({"price": "100", "tick": "1"}, "quote/base"),
            "volume_profile_poc": ({"profile": [{"price": "100", "volume": "5"}], "close": None}, "quote/base"),
            "executed_volume_delta": ({"buy": "5", "sell": "2"}, "base"),
            "wall_notional": ({"price": "100", "size": "2"}, "quote"),
            "untouched_decimal_levels": ({"candles": []}, "quote/base"),
            "tape_velocity_metrics": ({"events": [], "level_price": "100", "tick_size": "1",
                "window_ms": 1000, "proximity_ticks": "1", "now_ms": 1000,
                "observed_price": None, "contiguous": True}, "mixed"),
            "flow_window_metrics": ({"events": [], "now_ms": 1000, "window_seconds": 1}, "mixed"),
            "aggregate_orderflow": ({"trades": [], "mode": "time", "interval_ms": 1000,
                "tick_size": None, "initial_delta": "0"}, "mixed"),
            "orderflow_volume_metrics": ({"trades": [], "initial_delta": "0"}, "mixed"),
            "wall_turnover_ratios": ({"price": "100", "size": "2",
                "turnovers": {"60": "200", "300": "200", "3600": "200"}}, "mixed"),
        }
        self.assertEqual(api.ALGORITHMS, frozenset(vectors))
        dto = request("price_bucket")
        dto["operations"] = [{"operation": name, "input": args}
                             for name, (args, _) in vectors.items()]
        result = api.compute_batch(dto)
        self.assertEqual(result["schema"], "math.market.result.v1")
        self.assertEqual([(r["operation"], r["unit"]) for r in result["results"]],
                         [(name, unit) for name, (_, unit) in vectors.items()])
        self.assertEqual(result["results"][0]["value"], "100")
        self.assertEqual(result["results"][1]["value"], "100")
        self.assertEqual(result["results"][2]["value"], "3")
        self.assertEqual(result["results"][3]["value"], "200")
        self.assertFalse(result["execution_authority"])
        self.assertFalse(result["trading_authorized"])

    def test_unadvertised_operation_refused_without_mocks(self):
        for name in ("future_operation_without_handler", "pattern_discovery", "math.research.v1"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "^UNKNOWN_OPERATION$"):
                    api.compute_batch(request(name))

    def test_wrong_schema_refused_without_mocks(self):
        dto = request("volume_profile_poc")
        dto["schema"] = "math.market.compute.v2"
        with self.assertRaisesRegex(ValueError, "^INVALID_CONTRACT$"):
            api.compute_batch(dto)


    def test_research_schema_refused_by_real_process(self):
        import sys
        if sys.flags.isolated:
            require_installed_boundary()
        else:
            # Local source runs still exercise the real process, not a mock.
            _research_schema_refusal(isolated=False)


def require_installed_boundary():
    """Opt-in verification in a non-editable installed Math SDK environment.

    Launch from outside the checkout with:
      <venv-python> -I /absolute/path/to/this_test.py --require-installed
    No wheel build, package installation or deployment is performed here.
    """
    import hashlib
    import importlib.metadata
    import json
    from pathlib import Path
    import sys

    if not sys.flags.isolated:
        raise RuntimeError("installed verification requires python -I")
    distribution = importlib.metadata.distribution("math-sdk")
    direct_url = distribution.read_text("direct_url.json")
    if direct_url and json.loads(direct_url).get("dir_info", {}).get("editable"):
        raise RuntimeError("editable installs are not accepted")
    import math_backtest
    for module, relative in ((api, "market_compute_api.py"),
                             (math_backtest, "math_backtest/__init__.py")):
        if not any(str(entry) == relative for entry in distribution.files or ()):
            raise RuntimeError("module absent from installed distribution RECORD")
        if Path(module.__file__).resolve() != Path(distribution.locate_file(relative)).resolve():
            raise RuntimeError("module did not originate from installed distribution")
        print(relative, hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest())

    _research_schema_refusal(isolated=True)


def _research_schema_refusal(*, isolated):
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys
    import tempfile
    import math_backtest

    # The draft must be refused by the real process ABI before history I/O.
    env = dict(os.environ)
    if not isolated:
        env["PYTHONPATH"] = str(Path(math_backtest.__file__).resolve().parent.parent)
    flags = ["-I"] if isolated else ["-B"]
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        history = root / "history"
        history.mkdir()
        req, out = root / "request.json", root / "result.json"
        req.write_text(json.dumps({"schema": "math.research.v1", "job_id": "m-r77"}),
                       encoding="utf-8")
        process = subprocess.run(
            [sys.executable, *flags, "-m", "math_backtest", "run-job",
             "--request", str(req), "--history-dir", str(history), "--result", str(out)],
            cwd=root, env=env, capture_output=True, text=True, timeout=30)
        if process.returncode != 2:
            raise RuntimeError(f"expected exit 2, got {process.returncode}: {process.stderr}")
        result = json.loads(out.read_text(encoding="utf-8"))
        expected = {"schema": "math.backtest.result.v1", "status": "FAILED",
                    "error": "UNSUPPORTED_SCHEMA", "history_sha256": {},
                    "execution_authority": False, "trading_authorized": False}
        if any(result.get(key) != value for key, value in expected.items()):
            raise RuntimeError(f"unexpected refusal: {result!r}")
        print("run-job research schema refusal: PASS", "installed" if isolated else "source mode")


if __name__ == "__main__":
    import sys
    if "--require-installed" in sys.argv:
        sys.argv.remove("--require-installed")
        require_installed_boundary()
    unittest.main()
