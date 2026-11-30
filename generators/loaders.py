"""Thin I/O layer: writes already-generated data to PostgreSQL.

All loads are idempotent: DDL uses IF NOT EXISTS and rows are inserted with
ON CONFLICT DO NOTHING, so re-running never duplicates data.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# Parents before children (foreign keys).
LOAD_ORDER = ["categorias", "vendedores", "compradores", "productos", "pedidos", "detalle_pedido", "pagos"]

_AUDIT = ["created_at", "updated_at"]
TABLE_COLUMNS: dict[str, list[str]] = {
    "categorias": ["id", "nombre", *_AUDIT],
    "vendedores": ["id", "nombre", "correo", "provincia", *_AUDIT],
    "compradores": ["id", "nombre", "correo", "direccion", "provincia", *_AUDIT],
    "productos": ["id", "vendedor_id", "categoria_id", "nombre", "precio", "activo", *_AUDIT],
    "pedidos": ["id", "comprador_id", "vendedor_id", "canal", "estado", "monto", "fecha_pedido", *_AUDIT],
    "detalle_pedido": ["id", "pedido_id", "producto_id", "cantidad", "precio_unitario", "subtotal", *_AUDIT],
    "pagos": ["id", "pedido_id", "metodo", "estado", "monto", "fecha_pago", *_AUDIT],
}


def build_insert_sql(table: str, columns: list[str]) -> str:
    return f"INSERT INTO {table} ({', '.join(columns)}) VALUES %s ON CONFLICT (id) DO NOTHING"


def connect_postgres():
    return psycopg2.connect(
        host=os.getenv("MARKETPLACE_DB_HOST", "postgres"),
        port=int(os.getenv("MARKETPLACE_DB_PORT", "5432")),
        dbname=os.getenv("MARKETPLACE_DB_NAME", "marketplace"),
        user=os.getenv("MARKETPLACE_DB_USER", "marketplace"),
        password=os.getenv("MARKETPLACE_DB_PASSWORD", "marketplace_dev"),
    )


def apply_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


def load_postgres(conn, data: dict[str, list[dict]]) -> dict[str, int]:
    """Insert every table in FK order; returns the number of rows offered per table."""
    counts = {}
    with conn.cursor() as cur:
        for table in LOAD_ORDER:
            columns = TABLE_COLUMNS[table]
            rows = [tuple(row[c] for c in columns) for row in data[table]]
            execute_values(cur, build_insert_sql(table, columns), rows, page_size=1000)
            counts[table] = len(rows)
    conn.commit()
    return counts
