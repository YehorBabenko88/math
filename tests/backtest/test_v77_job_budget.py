"""Aggregate job budget regression; small real files, no giant allocations."""
import json

import pytest

from math_backtest import contract
from math_backtest.__main__ import main as cli_main
from .test_job_contract import history, request, write_job, run_cli


def small_job():
    symbols = [f'S{i:03}' for i in range(256)]
    docs = {s: history(s, n=1) for s in symbols}
    for doc in docs.values():
        doc['derivatives'] = [{'open_time': doc['start_ms'], 'mark_price': '100'}]
    return request(symbols=symbols), docs


@pytest.mark.parametrize('delta', [1, 0, -1], ids=['limit-minus-one', 'exact', 'limit-plus-one'])
def test_aggregate_bytes_256(tmp_path, monkeypatch, delta):
    req, docs = small_job()
    job = write_job(tmp_path, req, docs)
    total = sum(p.stat().st_size for p in job.rglob('*.json'))
    monkeypatch.setattr(contract, 'MAX_JOB_BYTES', total + delta, raising=False)
    decoded = []
    original = contract.parse_json_strict

    def observe(data):
        decoded.append(len(data))
        return original(data)

    monkeypatch.setattr(contract, 'parse_json_strict', observe)
    rc, result = run_cli(job)
    out = json.loads(result.read_bytes())
    # All individual files are legal. The deliberately short history makes
    # the admitted control fail window coverage, not the byte admission gate.
    assert rc == 2
    if delta < 0:
        assert out['error'] == 'HISTORY_UNREADABLE'
        assert len(decoded) == 256  # request + first 255 histories
    else:
        assert out['error'] == 'HISTORY_WINDOW_NOT_COVERED'
        assert len(decoded) == 257


@pytest.mark.parametrize('delta', [1, 0, -1], ids=['limit-minus-one', 'exact', 'limit-plus-one'])
def test_aggregate_rows_256(monkeypatch, delta):
    req, docs = small_job()
    monkeypatch.setattr(contract, 'MAX_JOB_ROWS', 512 + delta, raising=False)
    expanded = []
    original = contract.load_market_history

    def observe(doc, *args, **kwargs):
        expanded.append(doc['symbol'])
        return original(doc, *args, **kwargs)

    monkeypatch.setattr(contract, 'load_market_history', observe)
    out = contract.run_backtest(req, docs)
    if delta < 0:
        assert out['error'] == 'HISTORY_INVALID'
        assert not expanded
    else:
        assert out['error'] == 'HISTORY_WINDOW_NOT_COVERED'
        assert expanded == ['S000']


def test_normal_two_symbol_result_bytes(tmp_path):
    symbols = ['BTCUSDT', 'ETHUSDT']
    req = request(symbols=symbols)
    docs = {s: history(s, phase=i * 5.0) for i, s in enumerate(symbols)}
    expected = contract.canonical_result_bytes(contract.run_backtest(req, docs))
    job = write_job(tmp_path, req, docs)
    rc, result = run_cli(job)
    assert rc == 0
    assert result.read_bytes() == expected
