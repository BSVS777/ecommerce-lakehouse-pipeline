"""Least-privilege database roles and masked views (docs/security.md, D-30).

    python -m security.roles          # apply (idempotent); also what `security-init` runs

Four PostgreSQL roles and one MongoDB user, none of them owner or superuser:

    nifi_ingest   SELECT on the seven OLTP tables NiFi extracts
    soporte       SELECT on the masked views of schema `seguridad` (no base table)
    bi_lector     SELECT on schema `dw` (Metabase)
    respaldo      read-only everywhere (pg_read_all_data), used by pg_dump
    mongo_lector  MongoDB `read` on database `marketplace`

The role `dw` stays the ETL owner. Statements live in security/sql/*.sql; this module
creates the roles (passwords come from the environment, never from a file), runs the SQL
files and creates the MongoDB user. Running it twice leaves the same privileges.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable, Mapping

import psycopg2
import pymongo
from psycopg2 import sql

SQL_DIR = Path(__file__).resolve().parent / "sql"

# role -> (environment variable with its password, development default)
ROLES = {
    "nifi_ingest": ("NIFI_DB_PASSWORD", "nifi_ingest_dev"),
    "soporte": ("SUPPORT_DB_PASSWORD", "soporte_dev"),
    "bi_lector": ("BI_DB_PASSWORD", "bi_lector_dev"),
    "respaldo": ("BACKUP_DB_PASSWORD", "respaldo_dev"),
}
# Attributes fixed by the code, so a role can never silently gain more than it needs.
ROLE_OPTIONS = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"

MONGO_READER = "mongo_lector"
MONGO_READER_ENV = ("MONGO_READER_PASSWORD", "mongo_lector_dev")

# (database, SQL file); `postgres` carries the cluster-wide statements.
SQL_STEPS = (("postgres", "cluster.sql"), ("marketplace", "marketplace.sql"), ("dw", "dw.sql"))


def role_passwords(env: Mapping[str, str]) -> dict[str, str]:
    return {role: env.get(var) or default for role, (var, default) in ROLES.items()}


def _admin_connection(env: Mapping[str, str], dbname: str):
    connection = psycopg2.connect(
        host=env.get("PG_HOST", "postgres"), port=5432, dbname=dbname,
        user=env.get("PG_ADMIN_USER", "postgres"), password=env.get("PG_ADMIN_PASSWORD", "postgres_dev"),
        connect_timeout=10,
    )
    connection.autocommit = True
    return connection


def ensure_roles(connection, passwords: Mapping[str, str], log: Callable[[str], None]) -> None:
    """Create each role, or reset its password and attributes when it already exists."""
    with connection.cursor() as cur:
        for role, password in passwords.items():
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
            verb = "ALTER" if cur.fetchone() else "CREATE"
            cur.execute(sql.SQL("{} ROLE {} WITH {} PASSWORD {}").format(
                sql.SQL(verb), sql.Identifier(role), sql.SQL(ROLE_OPTIONS), sql.Literal(password)))
            log(f"role {role}: {'updated' if verb == 'ALTER' else 'created'}")


def run_sql_file(connection, filename: str) -> None:
    """One file = one transaction, so a failure never leaves half-applied privileges."""
    connection.autocommit = False
    try:
        with connection.cursor() as cur:
            cur.execute((SQL_DIR / filename).read_text(encoding="utf-8"))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.autocommit = True


def ensure_mongo_reader(env: Mapping[str, str], log: Callable[[str], None]) -> None:
    """Read-only MongoDB user on the `marketplace` database (created or password reset)."""
    var, default = MONGO_READER_ENV
    client = pymongo.MongoClient(
        host=env.get("MONGO_HOST", "mongo"), username=env.get("MONGO_USER", "mongo"),
        password=env.get("MONGO_PASSWORD", "mongo_dev"), authSource="admin", serverSelectionTimeoutMS=10000,
    )
    try:
        admin = client["admin"]
        roles = [{"role": "read", "db": "marketplace"}]
        existing = admin.command("usersInfo", MONGO_READER)["users"]
        command = "updateUser" if existing else "createUser"
        admin.command(command, MONGO_READER, pwd=env.get(var) or default, roles=roles)
        log(f"mongo user {MONGO_READER}: {'updated' if existing else 'created'}")
    finally:
        client.close()


def apply(env: Mapping[str, str] = os.environ, log: Callable[[str], None] = print) -> None:
    root = _admin_connection(env, "postgres")
    try:
        ensure_roles(root, role_passwords(env), log)
    finally:
        root.close()
    for database, filename in SQL_STEPS:
        connection = _admin_connection(env, database)
        try:
            run_sql_file(connection, filename)
            log(f"applied {filename} on {database}")
        finally:
            connection.close()
    ensure_mongo_reader(env, log)


def main() -> int:
    started = time.time()
    apply(os.environ, log=lambda message: print(message, flush=True))
    print(f"security-init finished in {time.time() - started:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
