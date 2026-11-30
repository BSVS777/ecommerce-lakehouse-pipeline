"""PostgreSQL side of the warehouse load: connection, DDL, dimension upsert and
fact replacement. Everything here works on DataFrames already shaped by
`dw.model`; no business rule lives in this module."""
from __future__ import annotations

import io
import os
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

SQL_DIR = Path(__file__).resolve().parent / "sql"

# dimension table -> natural key column (the surrogate key is always `<name>_sk`)
NATURAL_KEY = {
    "dim_tiempo": "fecha",
    "dim_producto": "producto_id",
    "dim_vendedor": "vendedor_id",
    "dim_canal": "canal",
    "dim_mensajeria": "mensajeria_id",
}
DIMENSIONS = tuple(NATURAL_KEY)
# key of the maps used by dw.model -> dimension table
KEY_MAP_TABLES = {
    "tiempo": "dim_tiempo",
    "producto": "dim_producto",
    "vendedor": "dim_vendedor",
    "canal": "dim_canal",
    "mensajeria": "dim_mensajeria",
}


def surrogate_key(table: str) -> str:
    return f"{table[4:]}_sk"


def dsn() -> str:
    """Connection string. DW_DSN wins; AIRFLOW_CONN_DW (set in the Airflow container) is
    the same URI; the last fallback is the development default."""
    return (
        os.environ.get("DW_DSN")
        or os.environ.get("AIRFLOW_CONN_DW")
        or "postgresql://dw:dw_dev@postgres:5432/dw"
    )


def connect():
    return psycopg2.connect(dsn())


@contextmanager
def transaction(conn=None):
    """Use `conn` when given (the caller owns it), otherwise open one. Commits on success,
    rolls back on any error, so a load is all or nothing."""
    own = conn is None
    connection = connect() if own else conn
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        if own:
            connection.close()


def run_ddl(conn) -> None:
    """Create the schema, tables, indexes and unknown members if they are missing."""
    with conn.cursor() as cur:
        cur.execute((SQL_DIR / "ddl.sql").read_text(encoding="utf-8"))
    conn.commit()


def _python_records(df: pd.DataFrame) -> list[tuple]:
    """Rows as tuples of plain Python values: NaN / NA / NaT become None."""
    cleaned = df.astype(object).where(df.notna(), None)
    return list(cleaned.itertuples(index=False, name=None))


def upsert_dimension(conn, table: str, df: pd.DataFrame) -> dict:
    """SCD type 1: insert new natural keys, overwrite the attributes of existing ones
    (only when something changed). Surrogate keys of existing rows never change."""
    key = NATURAL_KEY[table]
    columns = list(df.columns)
    attributes = [c for c in columns if c != key]
    if attributes:
        assignments = ", ".join(f"{c} = EXCLUDED.{c}" for c in attributes)
        old = ", ".join(f"t.{c}" for c in attributes)
        new = ", ".join(f"EXCLUDED.{c}" for c in attributes)
        action = f"DO UPDATE SET {assignments} WHERE ({old}) IS DISTINCT FROM ({new})"
    else:
        action = "DO NOTHING"
    sql = (
        f"INSERT INTO dw.{table} AS t ({', '.join(columns)}) VALUES %s "
        f"ON CONFLICT ({key}) {action} RETURNING (xmax = 0)"
    )
    with conn.cursor() as cur:
        rows = execute_values(cur, sql, _python_records(df), page_size=1000, fetch=True) if len(df) else []
    inserted = sum(1 for (is_insert,) in rows if is_insert)
    return {"rows": len(df), "inserted": inserted, "updated": len(rows) - inserted, "unchanged": len(df) - len(rows)}


def replace_fact(conn, table: str, df: pd.DataFrame) -> int:
    """Empty the fact table and bulk-load `df` with COPY. The caller commits, so a failure
    after the DELETE leaves the previous content in place."""
    columns = list(df.columns)
    buffer = io.StringIO()
    df.to_csv(buffer, index=False, header=False)
    buffer.seek(0)
    with conn.cursor() as cur:
        cur.execute(f"DELETE FROM dw.{table}")
        cur.copy_expert(f"COPY dw.{table} ({', '.join(columns)}) FROM STDIN WITH (FORMAT csv)", buffer)
    return len(df)


def load_key_maps(conn) -> dict[str, dict]:
    """natural key -> surrogate key for every dimension (the unknown member included)."""
    maps = {}
    with conn.cursor() as cur:
        for name, table in KEY_MAP_TABLES.items():
            cur.execute(f"SELECT {NATURAL_KEY[table]}, {surrogate_key(table)} FROM dw.{table}")
            maps[name] = dict(cur.fetchall())
    return maps
