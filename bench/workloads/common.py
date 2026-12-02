"""Shared helpers of the workloads: result records and per-operation timing."""
from __future__ import annotations

import math
import random
import time
from typing import Callable, Sequence

from bench import stats

DECIMALS = 4


def make_record(workload: str, engine: str, samples: Sequence[float], *, unit: str, better: str,
                sample_kind: str, warmup: int, params: dict | None = None) -> dict:
    """One entry of `results.json` from raw samples (statistics rounded to 4 decimals)."""
    summary = stats.summarize(samples)
    record = {"workload": workload, "engine": engine, "unit": unit, "better": better,
              "sample_kind": sample_kind, "n": summary["n"], "warmup": warmup}
    for field in ("min", "median", "p95", "mean", "max"):
        record[field] = round(summary[field], DECIMALS)
    record["params"] = params or {}
    return record


def time_each(operation: Callable[[object], object], arguments: Sequence) -> list[float]:
    """Latency in ms of `operation(argument)` for every argument, one sample each."""
    samples = []
    for argument in arguments:
        start = time.perf_counter()
        operation(argument)
        samples.append((time.perf_counter() - start) * 1000)
    return samples


def operation_samples(operation: Callable[[object], object], draw: Callable[[random.Random], Sequence],
                      repetitions: int, warmup: int, rng: random.Random) -> list[float]:
    """Run `warmup` repetitions (discarded) and `repetitions` measured ones; each repetition times
    every operation of a freshly drawn batch of arguments. Returns all the single-operation latencies."""
    for _ in range(warmup):
        time_each(operation, draw(rng))
    samples: list[float] = []
    for _ in range(repetitions):
        samples += time_each(operation, draw(rng))
    return samples


def close_enough(a: float, b: float, tolerance: float = 0.01) -> bool:
    return math.isclose(a, b, abs_tol=tolerance)


def throughput_samples(durations_ms: Sequence[float], items: float) -> list[float]:
    """Convert run durations (ms) to a rate (items per second)."""
    return [stats.throughput(items, ms / 1000) for ms in durations_ms]
