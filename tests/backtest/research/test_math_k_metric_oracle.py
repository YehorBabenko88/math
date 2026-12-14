"""Math K: independent exact-arithmetic oracle for closed-trade statistics.

Small synthetic inputs exercise the actual research kernel, not Grid/CLI/E2E.
The quadratic interval oracle is intentionally test-only.
"""
from fractions import Fraction
from math import inf
from types import SimpleNamespace

import pytest
from math_backtest.research.statistics import evaluate_trades


def _rows(nets):
    return [SimpleNamespace(net_pnl=n, gross_pnl=n, fees=0.0,
                            entry_time=i * 10, exit_time=i * 10 + 5)
            for i, n in enumerate(nets)]


def _drawdown(nets):
    # Any peak-to-trough drop is the negative sum of a contiguous interval.
    q = tuple(Fraction.from_float(float(n)) for n in nets)
    return max([Fraction(0)] + [-sum(q[i:j], Fraction(0))
                               for i in range(len(q))
                               for j in range(i + 1, len(q) + 1)])


@pytest.mark.parametrize('nets', [(), (2, 0, -1, -3, 5), (-4, -2, 0, -3),
                                  (1, 2, 3), (0, 0)],
                         ids=['empty', 'mixed', 'losses', 'wins', 'flat'])
def test_exact_metric_oracle(nets):
    m = evaluate_trades(_rows(nets))
    q = [Fraction.from_float(float(n)) for n in nets]
    gains = sum((n for n in q if n > 0), Fraction(0))
    losses = -sum((n for n in q if n < 0), Fraction(0))
    total = sum(q, Fraction(0))
    assert (m.trades, m.wins, m.losses) == (len(q), sum(n > 0 for n in q),
                                           sum(n < 0 for n in q))
    assert m.win_rate == float(Fraction(m.wins, len(q))) if q else m.win_rate == 0
    assert m.net_pnl == m.gross_pnl == float(total)
    assert m.fees == 0
    assert m.expectancy == (float(total / len(q)) if q else 0)
    assert m.profit_factor == (float(gains / losses) if losses else inf if gains else 0)
    assert m.max_drawdown == float(_drawdown(nets))
    assert m.avg_holding_ms == (5 if q else 0)


@pytest.mark.parametrize('nets', [(1e16, -1.0, -1.0), (1e6, -1e-12)],
                         ids=['large-equity-unit-loss', 'small-loss-after-peak'])
def test_drawdown_preserves_representable_loss(nets):
    expected = float(_drawdown(nets))
    assert expected > 0
    assert evaluate_trades(_rows(nets)).max_drawdown == expected


def test_drawdown_exhaustive_short_paths():
    """Finite binary64 inputs; round the exact interval maximum only once."""
    from itertools import product

    values = (-1e16, -1.0, 0.0, 1.0, 1e16)
    mismatches = []
    for length in range(5):
        for nets in product(values, repeat=length):
            expected = float(_drawdown(nets))
            actual = evaluate_trades(_rows(nets)).max_drawdown
            if actual != expected:
                mismatches.append((nets, expected, actual))
    assert not mismatches, (len(mismatches), mismatches[:5])
