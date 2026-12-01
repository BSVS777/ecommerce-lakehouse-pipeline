"""Backup of PostgreSQL (`marketplace`, `dw`) and MongoDB (`marketplace`) into the lake
with a SHA-256 manifest (docs/security.md, decision D-33).

    python -m security.backup

Layout (partitioned by date like the rest of the lake, D-07 / D-08):

    s3://datalake/backups/fecha=YYYY-MM-DD/<backup_id>/marketplace.dump
                                                       dw.dump
                                                       mongo-marketplace.archive.gz
                                                       manifest.json      <- written last

`manifest.json` lists every artifact with its SHA-256, size and the row or document counts
at backup time; a backup without a manifest is incomplete and is never restored. The dumps
are taken with the read-only role `respaldo` and, for MongoDB, the read-only user
`mongo_lector`: a backup needs to read, never to write. Restoring is `security.restore`.

Limitation: the counts and the dump are two reads a moment apart. They are exact on a
quiet database (the OLTP and the warehouse only change when a load runs); a load running
during a backup can make the restore report a harmless difference.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping
from urllib.parse import quote_plus

import psycopg2
import pymongo
from psycopg2 import sql

from . import roles, storage

CHUNK = 1 << 20
# database -> schemas whose tables are counted in the manifest
PG_DATABASES = {"marketplace": ("public",), "dw": ("dw",)}
MONGO_DATABASE = "marketplace"
BACKUP_ROLE = "respaldo"


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def new_backup_id(now: datetime) -> str:
    return now.strftime("%Y%m%dT%H%M%SZ")


def backup_prefix(now: datetime, backup_id: str) -> str:
    return f"backups/fecha={now.strftime('%Y-%m-%d')}/{backup_id}/"


def build_manifest(backup_id: str, now: datetime, prefix: str, artifacts: list[dict], **extra) -> dict:
    return {
        "backup_id": backup_id,
        "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bucket": storage.BUCKET,
        "prefix": prefix,
        "algorithm": "sha256",
        **extra,
        "artifacts": [{**artifact, "key": prefix + artifact["name"]} for artifact in artifacts],
    }


# --- counts ---------------------------------------------------------------------------------------------


def postgres_row_counts(connection, schemas) -> dict[str, int]:
    """`schema.relation` -> row count for the tables and materialized views of `schemas`."""
    counts = {}
    with connection.cursor() as cur:
        cur.execute(
            "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = ANY(%s) AND c.relkind IN ('r', 'm') ORDER BY 1, 2",
            (list(schemas),),
        )
        relations = cur.fetchall()
        for schema, relation in relations:
            cur.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(relation)))
            counts[f"{schema}.{relation}"] = cur.fetchone()[0]
    connection.rollback()
    return counts


def mongo_row_counts(database) -> dict[str, int]:
    return {name: database[name].count_documents({}) for name in sorted(database.list_collection_names())
            if not name.startswith("system.")}


# --- connections and tools -------------------------------------------------------------------------------


def pg_settings(env: Mapping[str, str], user: str, password: str) -> dict:
    return {"host": env.get("PG_HOST", "postgres"), "port": 5432, "user": user, "password": password, "connect_timeout": 10}


def mongo_uri(env: Mapping[str, str], user: str, password: str) -> str:
    return f"mongodb://{quote_plus(user)}:{quote_plus(password)}@{env.get('MONGO_HOST', 'mongo')}:27017/?authSource=admin"


def run_tool(command: list[str], extra_env: Mapping[str, str] | None = None) -> None:
    result = subprocess.run(command, capture_output=True, text=True, env={**os.environ, **(extra_env or {})})
    if result.returncode != 0:
        tool = Path(command[0]).name
        raise RuntimeError(f"{tool} failed (exit {result.returncode}): {result.stderr.strip()[-800:]}")


def dump_postgres(env: Mapping[str, str], database: str, path: Path) -> None:
    settings = pg_settings(env, BACKUP_ROLE, roles.role_passwords(env)[BACKUP_ROLE])
    run_tool(["pg_dump", "--format=custom", "--host", settings["host"], "--username", settings["user"],
              "--dbname", database, "--file", str(path)], {"PGPASSWORD": settings["password"]})


def mongo_reader_credentials(env: Mapping[str, str]) -> tuple[str, str]:
    var, default = roles.MONGO_READER_ENV
    return roles.MONGO_READER, env.get(var) or default


def dump_mongo(env: Mapping[str, str], path: Path) -> None:
    user, password = mongo_reader_credentials(env)
    run_tool(["mongodump", f"--uri={mongo_uri(env, user, password)}", f"--db={MONGO_DATABASE}",
              f"--archive={path}", "--gzip", "--quiet"])


# --- the command ------------------------------------------------------------------------------------------


def run_backup(s3, env: Mapping[str, str], now: datetime | None = None, backup_id: str | None = None,
               workdir: Path | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    backup_id = backup_id or new_backup_id(now)
    prefix = backup_prefix(now, backup_id)
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(workdir or scratch)
        artifacts = []

        password = roles.role_passwords(env)[BACKUP_ROLE]
        for database, schemas in PG_DATABASES.items():
            path = directory / f"{database}.dump"
            connection = psycopg2.connect(dbname=database, **pg_settings(env, BACKUP_ROLE, password))
            try:
                counts = postgres_row_counts(connection, schemas)
            finally:
                connection.close()
            dump_postgres(env, database, path)
            artifacts.append({"name": path.name, "kind": "postgres", "database": database, "row_counts": counts})

        user, mongo_password = mongo_reader_credentials(env)
        client = pymongo.MongoClient(mongo_uri(env, user, mongo_password), serverSelectionTimeoutMS=10000)
        try:
            counts = mongo_row_counts(client[MONGO_DATABASE])
        finally:
            client.close()
        archive = directory / f"mongo-{MONGO_DATABASE}.archive.gz"
        dump_mongo(env, archive)
        artifacts.append({"name": archive.name, "kind": "mongo", "database": MONGO_DATABASE, "row_counts": counts})

        for artifact in artifacts:
            path = directory / artifact["name"]
            artifact["sha256"] = sha256_file(path)
            artifact["size_bytes"] = path.stat().st_size
            s3.upload_file(str(path), storage.BUCKET, prefix + artifact["name"],
                           ExtraArgs={"Metadata": {"sha256": artifact["sha256"]}})

    manifest = build_manifest(backup_id, now, prefix, artifacts, pg_user=BACKUP_ROLE, mongo_user=roles.MONGO_READER)
    # The manifest goes last: a backup without it is incomplete and is never restored or kept as "latest".
    s3.put_object(Bucket=storage.BUCKET, Key=prefix + "manifest.json", ContentType="application/json",
                  Body=json.dumps(manifest, indent=2).encode("utf-8"))
    return manifest


def format_summary(manifest: dict) -> str:
    created = datetime.strptime(manifest["created_at"], "%Y-%m-%dT%H:%M:%SZ").strftime("%d/%m/%Y %H:%M:%S")
    lines = [f"Backup {manifest['backup_id']} ({created} UTC) -> s3://{manifest['bucket']}/{manifest['prefix']}", ""]
    header = f"{'artifact':<32}{'size (bytes)':>14}  {'rows/docs':>10}  sha256"
    lines += [header, "-" * 100]
    for artifact in manifest["artifacts"]:
        total = sum(artifact["row_counts"].values())
        lines.append(f"{artifact['name']:<32}{artifact['size_bytes']:>14,}  {total:>10,}  {artifact['sha256']}")
    lines += ["", f"manifest: s3://{manifest['bucket']}/{manifest['prefix']}manifest.json",
              "restore:  docker compose run --rm restore"]
    return "\n".join(lines)


def main() -> int:
    manifest = run_backup(storage.make_client(), os.environ)
    print(format_summary(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
