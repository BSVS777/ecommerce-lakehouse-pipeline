"""Thin I/O layer: writes already-generated data to PostgreSQL, MongoDB and CSV.

All loads are idempotent: DDL uses IF NOT EXISTS, PostgreSQL rows are inserted
with ON CONFLICT DO NOTHING, MongoDB documents are upserted by _id and CSV
files are rewritten atomically, so re-running never duplicates data.
"""
from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values
from pymongo import MongoClient, ReplaceOne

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


# ---------------------------------------------------------------- MongoDB

MONGO_COLLECTIONS = ["catalogo", "resenas"]


def connect_mongo() -> MongoClient:
    return MongoClient(
        host=os.getenv("MONGO_HOST", "mongo"),
        port=int(os.getenv("MONGO_PORT", "27017")),
        username=os.getenv("MONGO_USER", "mongo"),
        password=os.getenv("MONGO_PASSWORD", "mongo_dev"),
        authSource="admin",
        serverSelectionTimeoutMS=5000,
    )


def load_mongo(db, data: dict[str, list[dict]]) -> dict[str, int]:
    """Upsert documents by _id and create the lookup indexes."""
    counts = {}
    for name in MONGO_COLLECTIONS:
        operations = [ReplaceOne({"_id": doc["_id"]}, doc, upsert=True) for doc in data[name]]
        db[name].bulk_write(operations, ordered=False)
        counts[name] = len(operations)
    db["catalogo"].create_index("categoria")
    db["resenas"].create_index("producto_id")
    return counts


# -------------------------------------------------------------------- CSV

CSV_COLUMNS = {
    "envios": ["pedido_id", "mensajeria_id", "fecha_despacho", "fecha_entrega", "estado"],
    "mensajerias": ["mensajeria_id", "nombre", "cobertura"],
}


def _csv_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def write_csv(path, rows: list[dict], columns: list[str]) -> int:
    """Write a CSV atomically (temp file + rename); None becomes an empty field.

    A file whose content would not change is left untouched, so its modification
    time stays stable and file listers (NiFi ListFile) do not re-ingest it.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_csv_value(row[c]) for c in columns])
    if path.exists() and path.read_bytes() == temp.read_bytes():
        temp.unlink()
    else:
        os.replace(temp, path)
    return len(rows)
