"""Pure parts of the runner and of the workloads (no service needed)."""
import random

import pytest

from bench import catalog, run, schema
from bench.config import BenchConfig
from bench.workloads import common


def test_meminfo_is_converted_to_gb():
    assert run.parse_meminfo("MemTotal:        8123456 kB\nMemFree: 1 kB\n") == 7.7
    with pytest.raises(ValueError):
        run.parse_meminfo("nothing")


def test_make_record_summarizes_and_rounds():
    record = common.make_record("w", "e", [1.23456789, 2.0, 3.0], unit="ms", better="lower", sample_kind="run",
                                warmup=1, params={"items": 3})
    assert record["n"] == 3 and record["min"] == 1.2346 and record["median"] == 2.0
    assert record["params"] == {"items": 3}


def test_built_document_is_valid_for_the_schema():
    records = [common.make_record(w, e, [1.0, 2.0], unit="ms", better="lower", sample_kind="run", warmup=0)
               for w, e in catalog.all_expected()]
    env = {"host_os": "x", "platform": "p", "python": "3", "docker_cpus": 4, "docker_memory_gb": 7.7,
           "versions": {"postgresql": "16", "mongodb": "7", "kafka": "3.8.1", "minio": "2025"}}
    doc = run.build_document(BenchConfig.tiny(), env, records, 12.34)
    assert schema.validate_document(doc) == []
    assert doc["meta"]["seed"] == 417230865 and doc["meta"]["duration_s"] == 12.3
    assert "seed" not in doc["meta"]["config"]


def test_operation_samples_discard_warmup_and_use_fresh_batches():
    seen = []

    def draw(rng):
        return [rng.randint(1, 10**6) for _ in range(3)]

    samples = common.operation_samples(seen.append, draw, repetitions=2, warmup=1, rng=random.Random(1))
    assert len(seen) == 9  # (1 warm-up + 2 measured) x 3 operations
    assert len(samples) == 6
    assert len(set(seen)) > 3  # new arguments every repetition


def test_throughput_samples_convert_durations_to_rates():
    assert common.throughput_samples([500.0, 250.0], items=1000) == [2000.0, 4000.0]


def test_unknown_group_is_rejected_before_touching_any_service():
    with pytest.raises(ValueError, match="unknown groups"):
        run.run(BenchConfig.tiny(), only=["nope"])
