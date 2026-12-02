"""Small statistics helpers: percentiles, summaries and repeated timing (no numpy needed)."""
from __future__ import annotations

import time
from typing import Callable, Sequence


def percentile(samples: Sequence[float], q: float) -> float:
    """Percentile `q` (0-100) with linear interpolation between ranks (numpy's default method)."""
    if not samples:
        raise ValueError("percentile of an empty sample")
    if not 0 <= q <= 100:
        raise ValueError(f"q must be between 0 and 100, got {q}")
    ordered = sorted(samples)
    rank = (len(ordered) - 1) * q / 100
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def summarize(samples: Sequence[float]) -> dict:
    """n, min, median, p95, mean and max of the samples (the input is not modified)."""
    if not samples:
        raise ValueError("summary of an empty sample")
    return {
        "n": len(samples),
        "min": min(samples),
        "median": percentile(samples, 50),
        "p95": percentile(samples, 95),
        "mean": sum(samples) / len(samples),
        "max": max(samples),
    }


def timed_repetitions(work: Callable[[], object], repetitions: int, warmup: int,
                      prepare: Callable[[], object] | None = None) -> list[float]:
    """Run `work` `warmup` times (discarded) and then `repetitions` times; return the durations in ms.
    `prepare` runs before every run and is not timed (for example to empty a table)."""
    for _ in range(warmup):
        if prepare:
            prepare()
        work()
    durations = []
    for _ in range(repetitions):
        if prepare:
            prepare()
        start = time.perf_counter()
        work()
        durations.append((time.perf_counter() - start) * 1000)
    return durations


def throughput(items: float, seconds: float) -> float:
    """Items per second."""
    if seconds <= 0:
        raise ValueError("elapsed time must be positive")
    return items / seconds
