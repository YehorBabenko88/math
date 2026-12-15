"""X r81 pure provider vectors; transport acceptance is separately required."""
import hashlib
import json

import pytest

from market_compute_api import compute_batch, SCHEMA


def request(profile, close=None):
    return {"schema": SCHEMA, "execution_authority": False,
            "source": {"snapshot_sha256": "a" * 64, "as_of_ms": 60000,
                       "units": {"price": "quote/base", "volume": "base"}},
            "operations": [{"operation": "volume_profile_poc",
                            "input": {"profile": profile, "close": close}}]}


def rows(*pairs):
    return [{"price": p, "volume": v} for p, v in pairs]


@pytest.mark.parametrize("profile,close,expected", [
    (rows(("101", "4"), ("100", "4")), None, "100"),
    (rows(("101", "4"), ("100", "4")), "100.9", "101"),
    (rows(("101", "4"), ("100", "4")), "100.5", "100"),
    ([], None, None),
])
def test_existing_poc_wire_vector(profile, close, expected):
    dto = request(profile, close)
    result = compute_batch(dto)
    raw = json.dumps(dto, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                     allow_nan=False).encode()
    assert result["request_sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["results"] == [{"operation": "volume_profile_poc",
                                  "unit": "quote/base", "value": expected}]
    assert result["source"] == dto["source"]
    assert result["execution_authority"] is False
    assert result["trading_authorized"] is False


@pytest.mark.parametrize("profile,close", [
    (rows(("100", "4"), ("100.0", "3")), None),
    (rows(("NaN", "4")), None),
    (rows(("100", "-1")), None),
    ([], "100"),
])
def test_existing_poc_wire_refusal(profile, close):
    with pytest.raises(ValueError):
        compute_batch(request(profile, close))


def test_unadvertised_level_and_first_seen_not_silently_substituted():
    dto = request(rows(("101", "4"), ("100", "4")))
    dto["operations"][0]["input"]["tie_policy"] = "first_seen"
    with pytest.raises(ValueError):
        compute_batch(dto)
    dto = request([])
    dto["operations"][0] = {"operation": "untouched_timeframe_levels", "input": {}}
    with pytest.raises(ValueError):
        compute_batch(dto)
