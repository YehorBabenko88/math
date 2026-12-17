"""Internal historical geometry adapter stage (review candidate, not API).

Historical source: Strattester 072d22214136148b47e82d21fec9e269bd7468ac,
strattester/research/protein_geometry.py, blob 7cf2b4064c487f98343308d47bb7f797ea2fe29c.
The existing owner must admit and account for full immutable source retrieval,
normalization, validation, full-history digest, this work and retained output
before invocation. No budget, source authority, or public route is granted here.
"""
from math import isfinite, log, sqrt


def _backbone_tail(closes: tuple[float, ...], *, window: int,
                   max_points: int) -> list[tuple[float, float, float]]:
    """Compute exactly the selected historical windows on admitted float data.

    This is the unique donor rolling-backbone stage, not a distance kernel.
    Caller performs historically compatible normalization and full-source hash.
    Validate the whole admitted history, even values outside the selected tail.
    Never use a tail digest as the source identity.
    """
    if type(closes) is not tuple:
        raise ValueError("IMMUTABLE_NORMALIZED_CLOSES_REQUIRED")
    if type(window) is not int or window < 2:
        raise ValueError("window must be >= 2")
    if type(max_points) is not int or max_points < 1:
        raise ValueError("max_points out of range")
    if len(closes) < window + 1:
        raise ValueError("insufficient close history")
    if any(type(p) is not float or not isfinite(p) or p <= 0 for p in closes):
        raise ValueError("closes must be positive finite numbers")
    count = min(max_points, len(closes) - window)
    # The first selected window needs exactly window+1 prices; adjacent
    # windows overlap. Keep their union, without changing float arithmetic.
    log_prices = [log(p) for p in closes[-(window + count):]]
    returns = [log_prices[i] - log_prices[i - 1] for i in range(1, len(log_prices))]
    points = []
    for end in range(window, len(returns) + 1):
        segment = returns[end - window:end]
        avg = sum(segment) / window
        variance = sum((r - avg) ** 2 for r in segment) / window
        points.append((segment[-1], sqrt(variance), sum(segment)))
    return points
