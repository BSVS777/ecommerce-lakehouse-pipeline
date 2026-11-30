import re

from loaders import LOAD_ORDER, SCHEMA_PATH, TABLE_COLUMNS, build_insert_sql
from relational import generate_relational

NON_COLUMN_KEYWORDS = {"PRIMARY", "FOREIGN", "UNIQUE", "CONSTRAINT", "CHECK"}


def _table_columns(sql: str, table: str) -> set[str]:
    match = re.search(r"CREATE TABLE IF NOT EXISTS " + table + r" \((.*?)\n\);", sql, re.S)
    assert match, f"{table} missing from schema.sql"
    columns = set()
    for line in match.group(1).splitlines():
        token = line.strip().split(" ")[0].strip(",")
        if token.isidentifier() and token.upper() not in NON_COLUMN_KEYWORDS:
            columns.add(token)
    return columns


def test_schema_defines_every_loaded_column():
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    for table in LOAD_ORDER:
        assert set(TABLE_COLUMNS[table]) <= _table_columns(sql, table)


def test_generated_rows_cover_every_loaded_column(small_config):
    data = generate_relational(small_config)
    for table in LOAD_ORDER:
        for column in TABLE_COLUMNS[table]:
            assert all(column in row for row in data[table]), (table, column)


def test_latent_fields_are_never_loaded():
    assert not any(c.startswith("_") for cols in TABLE_COLUMNS.values() for c in cols)


def test_insert_is_idempotent_by_primary_key():
    sql = build_insert_sql("categorias", ["id", "nombre"])
    assert sql == "INSERT INTO categorias (id, nombre) VALUES %s ON CONFLICT (id) DO NOTHING"


def test_load_order_respects_foreign_keys():
    pos = {t: i for i, t in enumerate(LOAD_ORDER)}
    assert pos["categorias"] < pos["productos"] and pos["vendedores"] < pos["productos"]
    assert pos["pedidos"] < pos["detalle_pedido"] and pos["productos"] < pos["detalle_pedido"]
    assert pos["pedidos"] < pos["pagos"] and pos["compradores"] < pos["pedidos"]
