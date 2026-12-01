"""The defense demo helper: corrupt the latest dump, show that restore refuses it, undo."""
import hashlib
import json

import pytest

from security import restore, tamper

from .fakes import FakeS3
from .test_backup_unit import seed_backup


def test_tamper_flips_one_byte_keeps_the_original_and_breaks_the_checksum(tmp_path):
    s3 = FakeS3()
    manifest = seed_backup(s3, payload=b"0123456789")
    key = manifest["artifacts"][0]["key"]
    assert tamper.tamper(s3, "marketplace.dump") == key
    assert s3.store[key] != b"0123456789" and len(s3.store[key]) == 10
    assert s3.store[key + ".orig"] == b"0123456789"
    files = restore.download_artifacts(s3, manifest, tmp_path)
    with pytest.raises(restore.ChecksumMismatch):
        restore.verify_artifacts(manifest, files)


def test_undo_puts_the_original_back_and_removes_the_copy(tmp_path):
    s3 = FakeS3()
    manifest = seed_backup(s3, payload=b"0123456789")
    key = manifest["artifacts"][0]["key"]
    tamper.tamper(s3, "marketplace.dump")
    tamper.undo(s3, "marketplace.dump")
    assert s3.store[key] == b"0123456789" and key + ".orig" not in s3.store
    restore.verify_artifacts(manifest, restore.download_artifacts(s3, manifest, tmp_path))


def test_tampering_twice_does_not_lose_the_original():
    s3 = FakeS3()
    manifest = seed_backup(s3, payload=b"0123456789")
    key = manifest["artifacts"][0]["key"]
    tamper.tamper(s3, "marketplace.dump")
    tamper.tamper(s3, "marketplace.dump")
    assert s3.store[key + ".orig"] == b"0123456789"
    assert s3.store[key] != b"0123456789"  # a second call must not flip the byte back


def test_undo_without_a_previous_tamper_is_an_error():
    s3 = FakeS3()
    seed_backup(s3)
    with pytest.raises(FileNotFoundError, match="nothing to undo"):
        tamper.undo(s3, "marketplace.dump")
