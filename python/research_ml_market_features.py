"""Causal external-series and live-microstructure feature attachment for research ML.

Provenance: donor YehorBabenko88/strattester, branch feat/research-e2e-cli
(head b610591), path strattester/ml/market_features.py, blob
36ec9b7726afce5e93b5dcfdadb92f04bea66c8c (functions attach_external_series,
attach_live_microstructure). Donor float semantics are preserved exactly.

Adaptation: rows are Math ``research_ml.FeatureRow`` records; the donor's
``known_at`` is Math's ``decision_ms`` (the instant the decision is taken, at
or after which an observation must already be known). Values are returned as
a read-only mapping like ``research_ml.build_feature_rows``. Observations are
caller-supplied (Grid history via the versioned adapter); nothing here reads
a market store or exchange.

Not ported: donor ``enrich_research_features`` (it depends on Strattester's
SMC/levels/volume-profile/volatility research modules, whose Math owners have
different, declared-availability contracts); see the triage owner decision.
"""
from dataclasses import replace
from types import MappingProxyType

from research_ml import FeatureRow


def _known(row):
    if type(row) is not FeatureRow:
        raise ValueError('ML_FEATURE_ROW')
    return int(row.decision_ms)


def _freeze(values):
    return MappingProxyType(dict(values))


def attach_external_series(rows, *, open_interest=(), long_short_ratio=(), funding=(),
                           open_interest_bar_ms=300_000, long_short_bar_ms=300_000):
    """Attach latest open interest, long/short ratio and funding known by each row."""
    oi = sorted((dict(x) for x in open_interest), key=lambda x: int(x.get('t', x.get('open_time', 0))))
    ls = sorted((dict(x) for x in long_short_ratio), key=lambda x: int(x.get('t', x.get('open_time', 0))))
    fd = sorted((dict(x) for x in funding), key=lambda x: int(x.get('t', x.get('funding_time', 0))))
    out = []
    for row in rows:
        known = _known(row); values = dict(row.values)
        prior_oi = [x for x in oi if int(x.get('known_at', int(x.get('t', x.get('open_time', 0))) + open_interest_bar_ms)) <= known]
        if prior_oi:
            cur = float(prior_oi[-1].get('value', 0.0)); prev = float(prior_oi[-2].get('value', cur)) if len(prior_oi) > 1 else cur
            values['open_interest'] = cur
            values['open_interest_change'] = cur / prev - 1.0 if prev else 0.0
        prior_ls = [x for x in ls if int(x.get('known_at', int(x.get('t', x.get('open_time', 0))) + long_short_bar_ms)) <= known]
        if prior_ls:
            values['long_short_ratio'] = float(prior_ls[-1].get('long_short_ratio', 0.0) or 0.0)
        prior_fd = [x for x in fd if int(x.get('known_at', x.get('t', x.get('funding_time', 0)))) <= known]
        if prior_fd:
            values['funding_rate'] = float(prior_fd[-1].get('rate', 0.0))
        out.append(replace(row, values=_freeze(values)))
    return tuple(out)


def attach_live_microstructure(rows, snapshots=(), *, max_age_ms=15000):
    """Attach only snapshots known by row. Missing/stale data are explicit, never silently zero-valued."""
    snaps = sorted((dict(x) for x in snapshots), key=lambda x: int(x.get('known_at', x.get('t', 0))))
    out = []; j = -1

    def ratio(a, b): return a / b if b else 0.0

    def imb(a, b): return ratio(a - b, a + b)
    for row in rows:
        known = _known(row)
        while j + 1 < len(snaps) and int(snaps[j + 1].get('known_at', snaps[j + 1].get('t', 0))) <= known: j += 1
        values = dict(row.values)
        if j < 0:
            values.update({'micro_available': 0.0, 'micro_stale': 0.0, 'micro_age_ms': -1.0})
        else:
            s = snaps[j]; sk = int(s.get('known_at', s.get('t', 0))); age = known - sk
            if age > int(max_age_ms):
                values.update({'micro_available': 0.0, 'micro_stale': 1.0, 'micro_age_ms': float(age)})
            else:
                bid = float(s.get('bid', 0)); ask = float(s.get('ask', 0)); mid = (bid + ask) / 2 if bid and ask else 0.0
                b1 = float(s.get('bid_depth_1', 0)); a1 = float(s.get('ask_depth_1', 0))
                b5 = float(s.get('bid_depth_5', 0)); a5 = float(s.get('ask_depth_5', 0))
                b25 = float(s.get('bid_depth_25', 0)); a25 = float(s.get('ask_depth_25', 0))
                buy = float(s.get('buy_volume', 0)); sell = float(s.get('sell_volume', 0)); total = buy + sell
                lb = float(s.get('large_buy_volume', 0)); lsv = float(s.get('large_sell_volume', 0)); large = lb + lsv
                addb = float(s.get('added_bid', 0)); adda = float(s.get('added_ask', 0))
                remb = float(s.get('removed_bid', 0)); rema = float(s.get('removed_ask', 0))
                values.update({
                    'micro_available': 1.0, 'micro_stale': 0.0, 'micro_age_ms': float(age),
                    'micro_book_reset': float(bool(s.get('book_reset', False))),
                    'micro_book_gap': float(bool(s.get('book_gap', False))),
                    'micro_trade_gap': float(bool(s.get('trade_gap', False))),
                    'micro_spread_pct': ratio(ask - bid, mid),
                    'micro_depth_imbalance_1': imb(b1, a1), 'micro_depth_imbalance_5': imb(b5, a5),
                    'micro_depth_imbalance_25': imb(b25, a25),
                    'micro_trade_delta': buy - sell, 'micro_trade_imbalance': ratio(buy - sell, total),
                    'micro_trade_count': float(s.get('trade_count', 0)),
                    'micro_large_trade_share': ratio(large, total),
                    'micro_large_trade_imbalance': ratio(lb - lsv, large),
                    'micro_added_liquidity_imbalance': imb(addb, adda),
                    'micro_removed_liquidity_imbalance': imb(remb, rema),
                    'micro_book_pressure': imb(b1 + .5 * b5, a1 + .5 * a5),
                    'micro_buy_absorption': ratio(buy, rema + adda),
                    'micro_sell_absorption': ratio(sell, remb + addb),
                })
                if mid and b1 + a1:
                    mp = (ask * b1 + bid * a1) / (b1 + a1)
                    values['micro_microprice_vs_mid'] = ratio(mp - mid, mid)
                else:
                    values['micro_microprice_vs_mid'] = 0.0
        out.append(replace(row, values=_freeze(values)))
    return tuple(out)
