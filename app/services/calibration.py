from collections.abc import Iterable
from math import sqrt

BANDS = [(0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.0)]


def wilson_low(k: int, n: int, z: float = 1.96) -> float:
    """Lower bound of the 95% Wilson interval for k agreements in n reviews."""
    if n == 0:
        return 0.0
    p = k / n
    centre = p + z * z / (2 * n)
    margin = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / (1 + z * z / n))


def calibrate(samples: Iterable[tuple[float, bool]], *, target: float, min_samples: int) -> dict:
    """Measure agreement per confidence band and the confidence above which it clears the target."""
    samples = list(samples)
    threshold = None
    trusted = True
    bands = []
    for lo, hi in reversed(BANDS):
        votes = [agreed for confidence, agreed in samples if lo <= confidence < hi or confidence == hi == 1.0]
        n, agreed = len(votes), sum(votes)
        low = wilson_low(agreed, n)
        # One weak band ends the walk: the threshold is a single cut, so it cannot skip over that band.
        trusted = trusted and n >= min_samples and low >= target
        if trusted:
            threshold = lo
        bands.append(
            {
                "lo": lo,
                "hi": hi,
                "n": n,
                "agreed": agreed,
                "rate": agreed / n if n else None,
                "wilson_low": low,
                "trusted": trusted,
            }
        )
    return {
        "reviewed": len(samples),
        "agreement": sum(agreed for _, agreed in samples) / len(samples) if samples else None,
        "threshold": threshold,
        "bands": bands[::-1],
    }
