"""Internal historical geometry adapter stage (review candidate, not API).

Historical source: Strattester 072d22214136148b47e82d21fec9e269bd7468ac,
strattester/research/protein_geometry.py, blob 7cf2b4064c487f98343308d47bb7f797ea2fe29c.
The existing owner must admit and account for full immutable source retrieval,
normalization, validation, full-history digest, this work and retained output
before invocation. No budget, source authority, or public route is granted here.
"""
from hashlib import sha256
import json
from math import isfinite, log, sqrt


def _validate_closes(closes: tuple[float, ...]) -> None:
    if type(closes) is not tuple:
        raise ValueError("IMMUTABLE_NORMALIZED_CLOSES_REQUIRED")
    if any(type(p) is not float or not isfinite(p) or p <= 0 for p in closes):
        raise ValueError("closes must be positive finite numbers")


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
    _validate_closes(closes)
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


def _full_history_digest(symbol: str, timeframe: str, timestamps: tuple[int, ...],
                         closes: tuple[float, ...]) -> str:
    """Historical encode_market SHA256, streamed from admitted normalized data.

    Preserve original JSON field order, separators, ASCII escaping, integer
    clocks and binary64 prices. Validation covers the complete immutable input.
    This is data identity only, not source authentication or a resource grant.
    """
    if type(symbol) is not str or not symbol or type(timeframe) is not str or not timeframe:
        raise ValueError("symbol and timeframe required")
    if type(timestamps) is not tuple or type(closes) is not tuple:
        raise ValueError("IMMUTABLE_NORMALIZED_SOURCE_REQUIRED")
    if len(timestamps) != len(closes):
        raise ValueError("timestamps/closes mismatch")
    if any(type(t) is not int or t < 0 for t in timestamps):
        raise ValueError("timestamps must increase strictly and be nonnegative integers")
    if any(timestamps[i - 1] >= timestamps[i] for i in range(1, len(timestamps))):
        raise ValueError("timestamps must increase strictly")
    _validate_closes(closes)
    payload = {"symbol": symbol, "timeframe": timeframe,
               "timestamps": timestamps, "closes": closes}
    digest = sha256()
    encoder = json.JSONEncoder(separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    for chunk in encoder.iterencode(payload):
        digest.update(chunk.encode("ascii"))
    return digest.hexdigest()
