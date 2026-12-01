"""Backup and restore logic that needs neither PostgreSQL nor MongoDB: checksums, manifest,
layout and the guarantee that a tampered artifact stops the restore before it starts."""
import hashlib
import json
from datetime import datetime, timezone

import pytest

from security import backup, restore

from .fakes import FakeS3

NOW = datetime(2026, 11, 30, 15, 30, 45, tzinfo=timezone.utc)


def test_sha256_file_matches_hashlib_for_large_files(tmp_path):
    path = tmp_path / "big.bin"
    path.write_bytes(b"abc" * 1_000_000)  # larger than one read chunk
    assert backup.sha256_file(path) == hashlib.sha256(b"abc" * 1_000_000).hexdigest()


def test_backup_layout_uses_the_fecha_partition_and_a_sortable_id():
    assert backup.new_backup_id(NOW) == "20261130T153045Z"
    assert backup.backup_prefix(NOW, "20261130T153045Z") == "backups/fecha=2026-11-30/20261130T153045Z/"


def test_manifest_lists_every_artifact_with_checksum_size_and_counts():
    artifacts = [
        {"name": "marketplace.dump", "kind": "postgres", "database": "marketplace", "sha256": "a" * 64,
         "size_bytes": 10, "row_counts": {"public.pedidos": 8000}},
    ]
    manifest = backup.build_manifest("20261130T153045Z", NOW, "backups/fecha=2026-11-30/20261130T153045Z/", artifacts)
    assert manifest["backup_id"] == "20261130T153045Z"
    assert manifest["created_at"] == "2026-11-30T15:30:45Z"
    entry = manifest["artifacts"][0]
    assert entry["key"] == "backups/fecha=2026-11-30/20261130T153045Z/marketplace.dump"
    assert entry["sha256"] == "a" * 64 and entry["row_counts"] == {"public.pedidos": 8000}
    json.dumps(manifest)  # serializable


def test_compare_counts_reports_every_difference():
    assert restore.compare_counts({"a": 1, "b": 2}, {"a": 1, "b": 2}) == []
    diffs = restore.compare_counts({"a": 1, "b": 2, "c": 3}, {"a": 1, "b": 5, "d": 1})
    assert any("b" in d and "2" in d and "5" in d for d in diffs)
    assert any("c" in d for d in diffs) and any("d" in d for d in diffs)


def test_restore_only_ever_touches_scratch_databases():
    assert restore.scratch_name("marketplace") == "marketplace_restore"
    assert restore.scratch_name("dw") == "dw_restore"
    with pytest.raises(ValueError, match="scratch"):
        restore.assert_scratch("marketplace")
    with pytest.raises(ValueError, match="scratch"):
        restore.assert_scratch("dw")
    restore.assert_scratch("dw_restore")


# --- manifest lookup -------------------------------------------------------------------------------------


def seed_backup(s3, backup_id="20261130T153045Z", fecha="2026-11-30", payload=b"dump-bytes"):
    prefix = f"backups/fecha={fecha}/{backup_id}/"
    artifact = {"name": "marketplace.dump", "kind": "postgres", "database": "marketplace",
                "key": prefix + "marketplace.dump", "sha256": hashlib.sha256(payload).hexdigest(),
                "size_bytes": len(payload), "row_counts": {"public.pedidos": 1}}
    manifest = {"backup_id": backup_id, "created_at": "2026-11-30T15:30:45Z", "prefix": prefix, "artifacts": [artifact]}
    s3.store[artifact["key"]] = payload
    s3.store[prefix + "manifest.json"] = json.dumps(manifest).encode()
    return manifest


def test_the_latest_backup_is_the_one_with_the_greatest_partition_and_id():
    s3 = FakeS3()
    seed_backup(s3, "20261101T000000Z", "2026-11-01")
    seed_backup(s3, "20261130T153045Z", "2026-11-30")
    seed_backup(s3, "20261130T090000Z", "2026-11-30")
    assert restore.find_manifest_key(s3).endswith("fecha=2026-11-30/20261130T153045Z/manifest.json")
    assert restore.find_manifest_key(s3, "20261101T000000Z").endswith("fecha=2026-11-01/20261101T000000Z/manifest.json")


def test_a_backup_without_manifest_is_not_a_backup():
    s3 = FakeS3()
    s3.put_many("backups/fecha=2026-11-30/20261130T153045Z/marketplace.dump")
    with pytest.raises(FileNotFoundError, match="manifest"):
        restore.find_manifest_key(s3)


# --- verification before restoring -----------------------------------------------------------------------


def test_verification_passes_for_untouched_artifacts(tmp_path):
    s3 = FakeS3()
    manifest = seed_backup(s3)
    files = restore.download_artifacts(s3, manifest, tmp_path)
    restore.verify_artifacts(manifest, files)  # no exception


def test_a_single_flipped_byte_is_detected(tmp_path):
    s3 = FakeS3()
    manifest = seed_backup(s3, payload=b"dump-bytes")
    key = manifest["artifacts"][0]["key"]
    s3.store[key] = b"dump-byteS"  # same length, one byte changed
    files = restore.download_artifacts(s3, manifest, tmp_path)
    with pytest.raises(restore.ChecksumMismatch, match="marketplace.dump"):
        restore.verify_artifacts(manifest, files)


def test_a_truncated_artifact_is_detected(tmp_path):
    s3 = FakeS3()
    manifest = seed_backup(s3, payload=b"dump-bytes")
    s3.store[manifest["artifacts"][0]["key"]] = b"dump"
    files = restore.download_artifacts(s3, manifest, tmp_path)
    with pytest.raises(restore.ChecksumMismatch, match="size"):
        restore.verify_artifacts(manifest, files)


def test_a_tampered_artifact_stops_the_restore_before_anything_is_restored(tmp_path, monkeypatch):
    s3 = FakeS3()
    manifest = seed_backup(s3)
    s3.store[manifest["artifacts"][0]["key"]] = b"tampered!!"

    def forbidden(*args, **kwargs):
        raise AssertionError("restore started although the checksum did not match")

    monkeypatch.setattr(restore, "restore_postgres", forbidden)
    monkeypatch.setattr(restore, "restore_mongo", forbidden)
    with pytest.raises(restore.ChecksumMismatch):
        restore.run_restore(s3, {}, backup_id=manifest["backup_id"], workdir=tmp_path)
