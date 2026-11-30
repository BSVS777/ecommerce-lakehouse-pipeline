"""Idempotent load against a real PostgreSQL (runs inside compose, skipped elsewhere)."""
import os
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")

from loaders import LOAD_ORDER, apply_schema, connect_postgres, load_postgres  # noqa: E402
from relational import generate_relational  # noqa: E402


@pytest.fixture()
def scratch_schema():
    if not os.getenv("MARKETPLACE_DB_HOST"):
        pytest.skip("no PostgreSQL configured (MARKETPLACE_DB_HOST unset)")
    try:
        conn = connect_postgres()
    except psycopg2.OperationalError as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL unreachable: {exc}")
    name = f"test_{uuid.uuid4().hex[:8]}"
    with conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {name}")
        cur.execute(f"SET search_path TO {name}")
    conn.commit()
    yield conn, name
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute(f"DROP SCHEMA {name} CASCADE")
    conn.commit()
    conn.close()


def test_loading_twice_does_not_duplicate_rows(scratch_schema, small_config):
    conn, _ = scratch_schema
    data = generate_relational(small_config)
    apply_schema(conn)
    apply_schema(conn)  # DDL is idempotent too
    first = load_postgres(conn, data)
    second = load_postgres(conn, data)
    assert first == {t: len(data[t]) for t in LOAD_ORDER}
    assert second == first
    with conn.cursor() as cur:
        for table in LOAD_ORDER:
            cur.execute(f"SELECT count(*) FROM {table}")
            assert cur.fetchone()[0] == len(data[table])
