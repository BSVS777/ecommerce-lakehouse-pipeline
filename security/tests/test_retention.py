"""Retention: objects older than their period (by `fecha=` partition) are removed,
dry-run by default, the latest backup is always kept."""
from datetime import date

import pytest

from security import retention

from .fakes import FakeS3

TODAY = date(2026, 11, 30)


def keys_for(s3):
    return set(s3.store)


def test_policy_has_a_period_for_every_zone_with_a_date_partition():
    assert set(retention.POLICY) == {"raw/", "rejected/", "reports/", "backups/"}
    assert all(days > 0 for days in retention.POLICY.values())
    assert retention.POLICY["backups/"] < retention.POLICY["raw/"]  # backups are copies: shortest life


def test_partition_date_is_read_from_the_fecha_segment():
    assert retention.partition_date("raw/kafka/clickstream/fecha=2026-10-01/x.json") == date(2026, 10, 1)
    assert retention.partition_date("curated/categorias/part-0000.parquet") is None
    assert retention.partition_date("raw/x/fecha=2026-13-45/x.json") is None  # not a real date


def test_dry_run_reports_expired_objects_and_deletes_nothing():
    s3 = FakeS3()
    s3.put_many("rejected/pedidos/fecha=2026-01-01/part.parquet", "rejected/pedidos/fecha=2026-11-20/part.parquet")
    report = retention.run(s3, TODAY, apply=False)
    assert report["applied"] is False
    assert report["zones"]["rejected/"]["expired"] == 1 and report["zones"]["rejected/"]["deleted"] == 0
    assert s3.deleted == [] and len(s3.store) == 2


def test_apply_deletes_only_expired_objects():
    s3 = FakeS3()
    s3.put_many(
        "rejected/pedidos/fecha=2026-01-01/old.parquet",       # 333 days > 90
        "rejected/pedidos/fecha=2026-11-20/recent.parquet",    # 10 days
        "reports/quality/fecha=2026-03-01/old.json",           # 274 days > 180
        "reports/dw/fecha=2026-11-29/recent.json",
        "raw/postgres/pedidos/fecha=2026-01-01/raw.json",      # 333 days < 365: kept
    )
    report = retention.run(s3, TODAY, apply=True)
    assert keys_for(s3) == {
        "rejected/pedidos/fecha=2026-11-20/recent.parquet",
        "reports/dw/fecha=2026-11-29/recent.json",
        "raw/postgres/pedidos/fecha=2026-01-01/raw.json",
    }
    assert report["total_deleted"] == 2


def test_an_object_exactly_at_the_limit_is_kept():
    s3 = FakeS3()
    s3.put_many("rejected/pedidos/fecha=2026-09-01/edge.parquet")  # exactly 90 days
    retention.run(s3, TODAY, apply=True)
    assert len(s3.store) == 1
    s3.put_many("rejected/pedidos/fecha=2026-08-31/over.parquet")  # 91 days
    retention.run(s3, TODAY, apply=True)
    assert keys_for(s3) == {"rejected/pedidos/fecha=2026-09-01/edge.parquet"}


def test_curated_and_undated_objects_are_never_deleted():
    s3 = FakeS3()
    s3.put_many("curated/pedidos/fecha=2020-01-01/part-0000.parquet", "curated/categorias/part-0000.parquet",
                "raw/postgres/categorias/readme.txt")
    report = retention.run(s3, TODAY, apply=True)
    assert len(s3.store) == 3 and report["total_deleted"] == 0
    assert report["zones"]["raw/"]["undated"] == 1


def backup_files(s3, fecha, backup_id, manifest=True):
    names = ["marketplace.dump", "dw.dump", "mongo-marketplace.archive.gz"] + (["manifest.json"] if manifest else [])
    s3.put_many(*(f"backups/fecha={fecha}/{backup_id}/{n}" for n in names))


def test_expired_backups_are_deleted_whole_but_the_latest_is_always_kept():
    s3 = FakeS3()
    backup_files(s3, "2026-09-01", "20260901T000000Z")   # 90 days > 30
    backup_files(s3, "2026-10-01", "20261001T000000Z")   # 60 days > 30
    backup_files(s3, "2026-10-15", "20261015T000000Z")   # 46 days > 30: the latest, kept anyway
    report = retention.run(s3, TODAY, apply=True)
    assert {k.split("/")[2] for k in s3.store} == {"20261015T000000Z"}
    assert len(s3.store) == 4  # the whole latest backup, manifest included
    assert report["zones"]["backups/"]["protected"] == 4


def test_an_incomplete_backup_without_manifest_is_never_the_protected_one():
    s3 = FakeS3()
    backup_files(s3, "2026-10-01", "20261001T000000Z")                    # complete, expired
    backup_files(s3, "2026-10-20", "20261020T000000Z", manifest=False)    # newer but incomplete, expired
    retention.run(s3, TODAY, apply=True)
    assert {k.split("/")[2] for k in s3.store} == {"20261001T000000Z"}


def test_recent_backups_are_all_kept():
    s3 = FakeS3()
    backup_files(s3, "2026-11-20", "20261120T000000Z")
    backup_files(s3, "2026-11-29", "20261129T000000Z")
    retention.run(s3, TODAY, apply=True)
    assert len(s3.store) == 8


def test_periods_can_be_overridden_per_zone():
    s3 = FakeS3()
    s3.put_many("rejected/pedidos/fecha=2026-11-20/x.parquet")  # 10 days
    retention.run(s3, TODAY, apply=True, policy={**retention.POLICY, "rejected/": 5})
    assert s3.store == {}


def test_parse_overrides_from_the_command_line():
    assert retention.parse_overrides(["raw=30", "backups=7"]) == {"raw/": 30, "backups/": 7}
    with pytest.raises(ValueError, match="unknown zone"):
        retention.parse_overrides(["curated=1"])
    with pytest.raises(ValueError):
        retention.parse_overrides(["raw=0"])
