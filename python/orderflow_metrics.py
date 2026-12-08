"""Pure, deterministic trade-side volume metrics (no network, database or orders)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable
from market_math import MAX_ORDERFLOW_BATCH, orderflow_volume_metrics, _orderflow_decimal


@dataclass(frozen=True)
class Trade:
    timestamp_ms: int
    price: Decimal
    volume: Decimal
    side: str  # buy, sell, or unknown


@dataclass(frozen=True)
class FlowMetrics:
    buy_volume: Decimal
    sell_volume: Decimal
    unknown_volume: Decimal
    delta: Decimal
    cumulative_delta: Decimal
    imbalance: Decimal | None
    trade_count: int


def _project_records(trades, *, expected_count=None):
    limit = MAX_ORDERFLOW_BATCH if expected_count is None else expected_count
    if type(limit) is not int or not 0 <= limit <= MAX_ORDERFLOW_BATCH:
        raise ValueError("invalid trade batch")
    refusal = "invalid trade batch" if expected_count is None else "META_COUNT_MISMATCH"
    # Retain no more than the existing Math batch limit. One additional
    # iterator read is needed to distinguish exact-limit from excess.
    if type(trades) in (list, tuple) and len(trades) > limit:
        raise ValueError(refusal)
    records = []
    for trade in trades:
        if len(records) >= limit:
            raise ValueError(refusal)
        records.append((trade.price, trade.volume, trade.side))
    if expected_count is not None and len(records) != expected_count:
        raise ValueError("META_COUNT_MISMATCH")
    return records


def _calculate_records(records, initial_delta):
    metrics = orderflow_volume_metrics(records, initial_delta)
    return FlowMetrics(
        metrics["buy_volume"], metrics["sell_volume"], metrics["unknown_volume"],
        metrics["delta"], metrics["cumulative_delta"], metrics["imbalance"],
        metrics["trade_count"]
    )


def calculate(trades: Iterable[Trade], *, initial_delta: Decimal = Decimal(0)) -> FlowMetrics:
    """Imbalance=(buy-sell)/(buy+sell); None when no classified volume exists."""
    if not isinstance(initial_delta, Decimal) or not initial_delta.is_finite():
        raise ValueError("initial_delta must be a finite Decimal")
    _orderflow_decimal(initial_delta)
    return _calculate_records(_project_records(trades), initial_delta)
