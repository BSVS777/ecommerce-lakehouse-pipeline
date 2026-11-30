"""Integration: runs the quality stage against the real MinIO lake.

Needs the stack up and NiFi raw objects for every source:

    docker compose run --rm quality-tests pytest -c quality/pytest.ini -q quality/tests -m integration
"""
import hashlib
import os
import time

import pytest

from quality import lake, run as quality_run
from quality.entities import ENTITIES

pytestmark = pytest.mark.integration

WAIT = int(os.environ.get("LAKE_TEST_TIMEOUT", "300"))


def wait_for_raw(s3):
    deadline = time.monotonic() + WAIT
    while True:
        missing = [e for e, spec in ENTITIES.items() if not lake.list_keys(s3, lake.raw_prefix(spec.source, e))]
        if not missing:
            return
        if time.monotonic() > deadline:
            pytest.fail(f"no raw objects yet for {missing} after {WAIT}s (is NiFi running?)")
        time.sleep(5)


def etags(s3, prefix):
    out = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=lake.BUCKET, Prefix=prefix):
        out.update({o["Key"]: o["ETag"] for o in page.get("Contents", [])})
    return out


def content_hash(s3, entity):
    frame = lake.read_curated(s3, entity)
    return hashlib.sha256(frame.to_json(orient="records", date_format="iso").encode()).hexdigest()


def raw_keys(s3):
    return {e: lake.list_keys(s3, lake.raw_prefix(spec.source, e)) for e, spec in ENTITIES.items()}


@pytest.fixture(scope="module")
def runs(real_s3):
    """Two consecutive runs over the same raw input. The Kafka producer keeps writing live
    events, so a pair is retried if a new raw object landed in between (then the input differs)."""
    wait_for_raw(real_s3)
    for _ in range(5):
        before = raw_keys(real_s3)
        first = quality_run.run(real_s3)
        snap1 = {z: etags(real_s3, z) for z in ("curated/", "rejected/")}
        hashes1 = {e: content_hash(real_s3, e) for e in ENTITIES}
        second = quality_run.run(real_s3)
        snap2 = {z: etags(real_s3, z) for z in ("curated/", "rejected/")}
        hashes2 = {e: content_hash(real_s3, e) for e in ENTITIES}
        if raw_keys(real_s3) == before:
            break
    else:
        pytest.fail("raw kept changing during every attempt; cannot compare two runs")
    return dict(first=first, second=second, snap=(snap1, snap2), hashes=(hashes1, hashes2))


def test_curated_partitions_exist_and_are_readable_parquet(real_s3, runs):
    for entity, spec in ENTITIES.items():
        keys = list(etags(real_s3, f"curated/{entity}/"))
        assert keys, entity
        if spec.partitioned:
            assert all("/fecha=" in k and k.endswith("/part-0000.parquet") for k in keys), entity
            assert len(keys) > 1, f"{entity} should span several business dates"
        assert len(lake.read_curated(real_s3, entity)) == runs["first"]["entities"][entity]["rows_accepted"]


@pytest.mark.parametrize("rule_id, entity, expected", [
    ("R02", "pedidos", 5), ("R03", "resenas", 6), ("R04", "envios", 6), ("R07", "resenas", 4),
])
def test_rejected_counts_match_the_injected_dirty_data(runs, real_s3, rule_id, entity, expected):
    assert runs["first"]["rules"][rule_id]["by_entity"][entity] == expected
    rejected = lake.read_rejected(real_s3, entity)
    assert (rejected["rule_id"] == rule_id).sum() == expected
    assert rejected.loc[rejected["rule_id"] == rule_id, "motivo"].str.len().min() > 0


def test_clickstream_duplicates_are_rejected(runs, real_s3):
    assert runs["first"]["rules"]["R01"]["total"] >= 50
    assert lake.read_curated(real_s3, "clickstream")["event_id"].is_unique


def test_canal_corrections_and_correo_flags(runs, real_s3):
    assert runs["first"]["rules"]["R05"]["total"] >= 19  # 20 injected; one may also be a rejected order
    assert set(lake.read_curated(real_s3, "pedidos")["canal"]) <= {"web", "app"}
    assert runs["first"]["rules"]["R06"]["total"] == 10
    assert lake.read_curated(real_s3, "compradores")["flag_correo_invalido"].sum() == 10


def test_report_exists_with_per_rule_counts(runs, real_s3):
    report = runs["first"]
    assert lake.report_key(report["run_date"]) in etags(real_s3, "reports/quality/")
    assert {"R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08"} <= set(report["rules"])
    assert report["raw_objects_read"] >= len(ENTITIES)
    for entity in report["entities"].values():
        assert {"rows_read", "rows_consolidated", "rows_accepted", "rows_rejected", "rows_corrected",
                "rows_flagged"} <= set(entity)


def test_running_twice_is_idempotent(runs):
    first, second = runs["snap"]
    assert first["curated/"] == second["curated/"]  # same keys and ETags: byte-identical objects
    assert first["rejected/"] == second["rejected/"]
    assert runs["hashes"][0] == runs["hashes"][1]
    for entity, stats in runs["first"]["entities"].items():
        again = runs["second"]["entities"][entity]
        for field in ("rows_accepted", "rows_rejected"):
            assert stats[field] == again[field], (entity, field)
