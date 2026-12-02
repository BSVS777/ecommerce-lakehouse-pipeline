"""Names of the only objects the benchmark may create or delete. Everything else is production data."""
from __future__ import annotations

PG_DATABASE = "bench"
MONGO_DATABASE = "bench"
KAFKA_TOPIC = "bench-events"
LAKE_PREFIX = "bench/"

_RULES = {
    "database": lambda v: v == "bench" or v.startswith("bench_"),
    "topic": lambda v: v.startswith("bench-"),
    "prefix": lambda v: v.startswith("bench/"),
}


def ensure_bench_name(kind: str, value: str) -> str:
    """Return `value` when it is a benchmark-owned name; raise ValueError for anything else."""
    if kind not in _RULES:
        raise ValueError(f"unknown kind of name: {kind}")
    if not _RULES[kind](value):
        raise ValueError(f"refusing to touch {kind} {value!r}: not a benchmark object")
    return value
