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


if __name__ == "__main__":
    unittest.main()
