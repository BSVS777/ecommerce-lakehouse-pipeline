"""Restore a backup into scratch targets after verifying its checksums (decision D-33).

    python -m security.restore                       # the latest backup
    python -m security.restore --backup-id 20261130T153045Z

Order of work, and why:

1. Download every artifact and the manifest from the lake.
2. Compute the SHA-256 and size of every artifact and compare with the manifest. ANY
   difference stops the command with exit status 2 before a single database is touched.
3. Restore into scratch targets only: databases `marketplace_restore` and `dw_restore`
   in PostgreSQL and `marketplace_restore` in MongoDB (dropped and recreated each run). The
   live databases are never written; restoring over them is a deliberate manual step.
4. Count rows and documents in every target and compare with the counts in the manifest
   (exit status 1 on any difference).

Restoring needs to create databases, so it runs with the administrator credentials, unlike
the backup, which only reads.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Mapping

import psycopg2
import pymongo

from . import backup, storage

SCRATCH_SUFFIX = "_restore"


class ChecksumMismatch(Exception):
    """An artifact does not match the checksum or size recorded in the manifest."""


def scratch_name(database: str) -> str:
    return f"{database}{SCRATCH_SUFFIX}"


def assert_scratch(name: str) -> None:
    """Every destructive step goes through this guard: only `*_restore` databases are ever dropped."""
    if not name.endswith(SCRATCH_SUFFIX):
        raise ValueError(f"'{name}' is not a scratch database (name must end with '{SCRATCH_SUFFIX}')")


# --- finding and verifying the backup ---------------------------------------------------------------------


def find_manifest_key(s3, backup_id: str | None = None) -> str:
    manifests = [k for k in storage.list_keys(s3, "backups/") if k.endswith("/manifest.json")]
    if backup_id:
        manifests = [k for k in manifests if f"/{backup_id}/" in k]
    if not manifests:
        raise FileNotFoundError(
            f"no backup with a manifest found{f' for id {backup_id}' if backup_id else ''}: run `docker compose run --rm backup`")
    return sorted(manifests)[-1]  # fecha=YYYY-MM-DD/<timestamp id> sorts chronologically


def load_manifest(s3, key: str) -> dict:
    return json.loads(s3.get_object(Bucket=storage.BUCKET, Key=key)["Body"].read())


def download_artifacts(s3, manifest: dict, destination: Path) -> dict[str, Path]:
    files = {}
    for artifact in manifest["artifacts"]:
        path = Path(destination) / artifact["name"]
        s3.download_file(storage.BUCKET, artifact["key"], str(path))
        files[artifact["name"]] = path
    return files


def verify_artifacts(manifest: dict, files: Mapping[str, Path]) -> None:
    problems = []
    for artifact in manifest["artifacts"]:
        path = files[artifact["name"]]
        size = path.stat().st_size
        if size != artifact["size_bytes"]:
            problems.append(f"{artifact['name']}: size {size} bytes, manifest says {artifact['size_bytes']}")
        digest = backup.sha256_file(path)
        if digest != artifact["sha256"]:
            problems.append(f"{artifact['name']}: sha256 {digest}, manifest says {artifact['sha256']}")
    if problems:
        raise ChecksumMismatch("CHECKSUM MISMATCH, nothing was restored:\n  " + "\n  ".join(problems))


def compare_counts(expected: Mapping[str, int], actual: Mapping[str, int]) -> list[str]:
    differences = []
    for name in sorted(set(expected) | set(actual)):
        if name not in actual:
            differences.append(f"{name}: expected {expected[name]}, missing after restore")
        elif name not in expected:
            differences.append(f"{name}: {actual[name]} rows found, not in the manifest")
        elif expected[name] != actual[name]:
            differences.append(f"{name}: expected {expected[name]}, restored {actual[name]}")
    return differences


# --- restoring ------------------------------------------------------------------------------------------------


def _admin(env: Mapping[str, str], dbname: str):
    settings = backup.pg_settings(env, env.get("PG_ADMIN_USER", "postgres"), env.get("PG_ADMIN_PASSWORD", "postgres_dev"))
    connection = psycopg2.connect(dbname=dbname, **settings)
    connection.autocommit = True
    return connection


def restore_postgres(env: Mapping[str, str], database: str, dump: Path, schemas) -> dict[str, int]:
    """Recreate `<database>_restore` from the dump and return its row counts."""
    target = scratch_name(database)
    assert_scratch(target)
    root = _admin(env, "postgres")
    try:
        with root.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
            cur.execute(f'CREATE DATABASE "{target}"')
    finally:
        root.close()
    backup.run_tool(
        ["pg_restore", "--no-owner", "--no-acl", "--exit-on-error", "--host", env.get("PG_HOST", "postgres"),
         "--username", env.get("PG_ADMIN_USER", "postgres"), "--dbname", target, str(dump)],
        {"PGPASSWORD": env.get("PG_ADMIN_PASSWORD", "postgres_dev")},
    )
    connection = _admin(env, target)
    try:
        return backup.postgres_row_counts(connection, schemas)
    finally:
        connection.close()


def restore_mongo(env: Mapping[str, str], archive: Path, database: str) -> dict[str, int]:
    """Restore the archive into `<database>_restore` and return its document counts."""
    target = scratch_name(database)
    assert_scratch(target)
    user, password = env.get("MONGO_USER", "mongo"), env.get("MONGO_PASSWORD", "mongo_dev")
    uri = backup.mongo_uri(env, user, password)
    client = pymongo.MongoClient(uri, serverSelectionTimeoutMS=10000)
    try:
        client.drop_database(target)
        backup.run_tool(["mongorestore", f"--uri={uri}", f"--archive={archive}", "--gzip", "--quiet",
                         f"--nsFrom={database}.*", f"--nsTo={target}.*"])
        return backup.mongo_row_counts(client[target])
    finally:
        client.close()


def run_restore(s3, env: Mapping[str, str], backup_id: str | None = None, workdir: Path | None = None) -> dict:
    manifest = load_manifest(s3, find_manifest_key(s3, backup_id))
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(workdir or scratch)
        files = download_artifacts(s3, manifest, directory)
        verify_artifacts(manifest, files)  # raises ChecksumMismatch: nothing below has run yet

        targets = []
        for artifact in manifest["artifacts"]:
            expected = artifact["row_counts"]
            if artifact["kind"] == "postgres":
                schemas = sorted({name.split(".")[0] for name in expected}) or list(backup.PG_DATABASES[artifact["database"]])
                actual = restore_postgres(env, artifact["database"], files[artifact["name"]], schemas)
                label = scratch_name(artifact["database"])
            else:
                actual = restore_mongo(env, files[artifact["name"]], artifact["database"])
                label = f"{scratch_name(artifact['database'])} (mongo)"
            differences = compare_counts(expected, actual)
            targets.append({"target": label, "artifact": artifact["name"], "relations": len(expected),
                            "rows": sum(actual.values()), "ok": not differences, "differences": differences})
    return {"backup_id": manifest["backup_id"], "checksums_verified": len(manifest["artifacts"]),
            "ok": all(t["ok"] for t in targets), "targets": targets}


def format_report(report: dict) -> str:
    lines = [f"Backup {report['backup_id']}: {report['checksums_verified']} artifacts, SHA-256 and size verified before restoring", ""]
    header = f"{'restored into':<34}{'relations':>10}{'rows/docs':>12}  result"
    lines += [header, "-" * 66]
    for target in report["targets"]:
        lines.append(f"{target['target']:<34}{target['relations']:>10}{target['rows']:>12,}  {'OK (counts match the manifest)' if target['ok'] else 'DIFFERENCES'}")
        lines += [f"    {difference}" for difference in target["differences"]]
    lines += ["", "RESULT: restore verified" if report["ok"] else "RESULT: restore does NOT match the manifest"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a backup's checksums, restore it into scratch targets, compare counts")
    parser.add_argument("--backup-id", help="backup to restore (default: the latest one)")
    args = parser.parse_args(argv)
    try:
        report = run_restore(storage.make_client(), os.environ, args.backup_id)
    except ChecksumMismatch as error:
        print(error, file=sys.stderr)
        return 2
    print(format_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
