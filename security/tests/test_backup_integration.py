"""Backup, restore and tamper detection against the real PostgreSQL, MongoDB and MinIO.
The backup is stored under a fixed old partition (fecha=2000-01-01) and removed afterwards,
so these tests never become the "latest backup" of a demo."""
import hashlib
import os
import subprocess
import sys
from datetime import datetime, timezone

import psycopg2
import pymongo
import pytest

from security import backup, restore, storage

pytestmark = pytest.mark.integration

TEST_NOW = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
BACKUP_ID = "20000101T120000Z"
PREFIX = f"backups/fecha=2000-01-01/{BACKUP_ID}/"


def delete_prefix(s3, prefix):
    keys = storage.list_keys(s3, prefix)
    if keys:
        s3.delete_objects(Bucket=storage.BUCKET, Delete={"Objects": [{"Key": k} for k in keys]})


def database_exists(name):
    connection = psycopg2.connect(host=os.environ.get("PG_HOST", "postgres"), user=os.environ.get("PG_ADMIN_USER", "postgres"),
                                  password=os.environ.get("PG_ADMIN_PASSWORD", "postgres_dev"), dbname="postgres")
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
            return cur.fetchone() is not None
    finally:
        connection.close()


@pytest.fixture(scope="module")
def stored_backup(s3):
    """One real backup, taken once; the tests below restore or tamper with copies of it."""
    delete_prefix(s3, PREFIX)
    manifest = backup.run_backup(s3, os.environ, now=TEST_NOW, backup_id=BACKUP_ID)
    yield manifest
    delete_prefix(s3, PREFIX)


def test_backup_stores_dumps_and_a_manifest_in_the_lake(stored_backup, s3):
    keys = storage.list_keys(s3, PREFIX)
    assert set(k.removeprefix(PREFIX) for k in keys) == {
        "marketplace.dump", "dw.dump", "mongo-marketplace.archive.gz", "manifest.json"}
    assert {a["kind"] for a in stored_backup["artifacts"]} == {"postgres", "mongo"}


def test_manifest_checksums_match_the_stored_bytes(stored_backup, s3):
    for artifact in stored_backup["artifacts"]:
        body = s3.get_object(Bucket=storage.BUCKET, Key=artifact["key"])["Body"].read()
        assert hashlib.sha256(body).hexdigest() == artifact["sha256"]
        assert len(body) == artifact["size_bytes"] > 0


def test_manifest_counts_rows_and_documents(stored_backup):
    by_name = {a["name"]: a for a in stored_backup["artifacts"]}
    assert by_name["marketplace.dump"]["row_counts"]["public.compradores"] == 2000
    assert by_name["marketplace.dump"]["row_counts"]["public.pedidos"] > 0
    assert by_name["dw.dump"]["row_counts"]["dw.fact_despachos"] > 0
    assert by_name["mongo-marketplace.archive.gz"]["row_counts"]["catalogo"] == 500


def test_the_backup_runs_with_the_read_only_role(stored_backup):
    assert stored_backup["pg_user"] == "respaldo"


def live_counts():
    admin = psycopg2.connect(host=os.environ.get("PG_HOST", "postgres"), user=os.environ.get("PG_ADMIN_USER", "postgres"),
                             password=os.environ.get("PG_ADMIN_PASSWORD", "postgres_dev"), dbname="marketplace")
    try:
        return backup.postgres_row_counts(admin, ["public"])
    finally:
        admin.close()


def test_restore_verifies_checksums_restores_into_scratch_and_compares_counts(stored_backup, s3, tmp_path):
    before = live_counts()
    report = restore.run_restore(s3, os.environ, backup_id=BACKUP_ID, workdir=tmp_path)
    assert report["ok"], report
    assert report["checksums_verified"] == len(stored_backup["artifacts"])
    assert {t["target"] for t in report["targets"]} == {"marketplace_restore", "dw_restore", "marketplace_restore (mongo)"}
    assert all(t["ok"] and t["differences"] == [] for t in report["targets"])
    assert database_exists("marketplace_restore") and database_exists("dw_restore")
    assert live_counts() == before  # the live database is untouched

    mongo = pymongo.MongoClient(host=os.environ.get("MONGO_HOST", "mongo"), username=os.environ.get("MONGO_USER", "mongo"),
                                password=os.environ.get("MONGO_PASSWORD", "mongo_dev"), authSource="admin")
    try:
        assert mongo["marketplace_restore"]["catalogo"].count_documents({}) == 500
    finally:
        mongo.close()


def tamper(s3, key):
    body = bytearray(s3.get_object(Bucket=storage.BUCKET, Key=key)["Body"].read())
    body[len(body) // 2] ^= 0xFF  # flip every bit of one byte in the middle
    s3.put_object(Bucket=storage.BUCKET, Key=key, Body=bytes(body))


def drop_scratch_databases():
    admin = psycopg2.connect(host=os.environ.get("PG_HOST", "postgres"), user=os.environ.get("PG_ADMIN_USER", "postgres"),
                             password=os.environ.get("PG_ADMIN_PASSWORD", "postgres_dev"), dbname="postgres")
    admin.autocommit = True
    try:
        with admin.cursor() as cur:
            for name in ("marketplace_restore", "dw_restore"):
                cur.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    finally:
        admin.close()


def test_a_tampered_dump_fails_the_command_and_nothing_is_restored(stored_backup, s3):
    drop_scratch_databases()
    original = s3.get_object(Bucket=storage.BUCKET, Key=PREFIX + "marketplace.dump")["Body"].read()
    tamper(s3, PREFIX + "marketplace.dump")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "security.restore", "--backup-id", BACKUP_ID],
            capture_output=True, text=True, env=os.environ,
        )
    finally:
        s3.put_object(Bucket=storage.BUCKET, Key=PREFIX + "marketplace.dump", Body=original)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "CHECKSUM MISMATCH" in result.stdout + result.stderr
    assert "marketplace.dump" in result.stdout + result.stderr
    # proof that the verification happens BEFORE restoring: no scratch database was even created
    assert not database_exists("marketplace_restore") and not database_exists("dw_restore")


def test_a_tampered_mongo_archive_is_detected_too(stored_backup, s3, tmp_path):
    original = s3.get_object(Bucket=storage.BUCKET, Key=PREFIX + "mongo-marketplace.archive.gz")["Body"].read()
    tamper(s3, PREFIX + "mongo-marketplace.archive.gz")
    try:
        with pytest.raises(restore.ChecksumMismatch, match="mongo-marketplace.archive.gz"):
            restore.run_restore(s3, os.environ, backup_id=BACKUP_ID, workdir=tmp_path)
    finally:
        s3.put_object(Bucket=storage.BUCKET, Key=PREFIX + "mongo-marketplace.archive.gz", Body=original)


def test_a_manifest_with_a_wrong_count_makes_the_restore_report_a_failure(stored_backup, s3, tmp_path):
    import json

    manifest = json.loads(s3.get_object(Bucket=storage.BUCKET, Key=PREFIX + "manifest.json")["Body"].read())
    original = json.dumps(manifest).encode()
    manifest["artifacts"][0]["row_counts"]["public.compradores"] += 1
    s3.put_object(Bucket=storage.BUCKET, Key=PREFIX + "manifest.json", Body=json.dumps(manifest).encode())
    try:
        report = restore.run_restore(s3, os.environ, backup_id=BACKUP_ID, workdir=tmp_path)
    finally:
        s3.put_object(Bucket=storage.BUCKET, Key=PREFIX + "manifest.json", Body=original)
    assert not report["ok"]
    assert any("public.compradores" in d for t in report["targets"] for d in t["differences"])
