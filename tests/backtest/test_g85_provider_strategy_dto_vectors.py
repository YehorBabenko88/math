"""G r85: shared strategy DTO refusal vectors for X's single provider lane.

The integrated job contract is the oracle. The HTTP assertion is a handoff
helper, not an installed-provider test: X r84 advertises no strategy operation.
X must bind it to its authenticated, owner-approved DTO route and run the
actual worker/HTTP transport. Do not add a competing endpoint for this test.
"""
import copy

import pytest

from math_backtest.contract import ContractError, validate_request

BASE = {
    "schema": "math.backtest.job.v1", "job_id": "g85-dto",
    "strategy": {"id": "legacy_grid", "version": "1.0", "parameters": {}},
    "symbols": ["BTCUSDT"], "start_ms": 0, "end_ms": 60000,
    "timeframe": "1m",
}

REFUSALS = [
    pytest.param("legacy_grid", "1.0", {"variant": v},
                 "UNSUPPORTED_VARIANT_SELECTION", id=name)
    for name, v in [
        ("base", "BASE"), ("known", "LOW_FIRST_TOUCH"),
        ("unknown", "not-a-variant"), ("null", None),
        ("empty-string", ""), ("empty-list", []), ("empty-object", {}),
        ("false", False), ("zero", 0),
    ]
] + [
    pytest.param("legacy_grid", "1.0", {"variant": None, "other": 1},
                 "UNSUPPORTED_VARIANT_SELECTION", id="literal-key-precedence"),
    pytest.param("legacy_grid", "1.0", {"other": 1},
                 "UNSUPPORTED_PARAMETERS", id="other-parameter"),
    pytest.param("BASE", "1.0", {"variant": "BASE"},
                 "UNKNOWN_STRATEGY", id="result-key-not-strategy"),
    pytest.param("legacy_grid", "9.9", {"variant": None},
                 "UNKNOWN_STRATEGY", id="unknown-version-precedence"),
]


def job(strategy_id, version, parameters):
    dto = copy.deepcopy(BASE)
    dto["strategy"] = {"id": strategy_id, "version": version,
                       "parameters": copy.deepcopy(parameters)}
    return dto


def assert_provider_refusal(status, body, expected_code):
    """Proposed 422 mapping for otherwise valid DTOs, using X's error envelope.

    Invoke on decoded real authenticated HTTP reply, not a mocked worker.
    If B/X changes the error schema, update only this transport assertion
    together with their approved contract, not the refusal vectors.
    """
    assert status == 422
    assert set(body) == {"schema", "code", "correlation_id"}
    assert body["schema"] == "math.provider.error.v1"
    assert body["code"] == expected_code
    assert isinstance(body["correlation_id"], str) and body["correlation_id"]


@pytest.mark.parametrize("strategy_id,version,parameters,expected_code", REFUSALS)
def test_g85_integrated_oracle(strategy_id, version, parameters, expected_code):
    dto = job(strategy_id, version, parameters)
    before = copy.deepcopy(dto)
    with pytest.raises(ContractError) as exc:
        validate_request(dto)
    assert exc.value.code == expected_code
    assert dto == before


def test_g85_no_selection_is_valid_full_suite_request():
    dto = copy.deepcopy(BASE)
    definition = validate_request(dto)
    assert (definition.id, definition.version) == ("legacy_grid", "1.0")
    assert dto == BASE
