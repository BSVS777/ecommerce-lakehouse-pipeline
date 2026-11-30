"""Integration tests: real PostgreSQL and MinIO. The curated zone must exist
(`docker compose run --rm quality` after NiFi has written raw)."""
import json

import psycopg2
import psycopg2.errors
import pytest

from dw import db, load, run, validate
from .conftest import table_snapshot


def test_ddl_can_be_applied_twice_and_creates_the_star_schema(conn):
    db.run_ddl(conn)
    db.run_ddl(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'dw'")
        tables = {row[0] for row in cur.fetchall()}
    assert {"dim_tiempo", "dim_producto", "dim_vendedor", "dim_canal", "dim_mensajeria",
            "fact_actividad_producto", "fact_despachos"} <= tables


def test_unknown_member_exists_with_surrogate_key_minus_one(conn):
    db.run_ddl(conn)
    with conn.cursor() as cur:
        for table in ("dim_producto", "dim_vendedor", "dim_canal", "dim_mensajeria"):
            cur.execute(f"SELECT count(*) FROM dw.{table} WHERE {table[4:]}_sk = -1")
            assert cur.fetchone()[0] == 1, table


def test_full_load_succeeds_and_validates(loaded_warehouse, s3):
    result = validate.validate(s3=s3, write_report=False)
    assert result["ok"], [c for c in result["checks"] if not c["ok"]]


def test_no_personal_data_columns_in_the_warehouse(loaded_warehouse, conn):
    with conn.cursor() as cur:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'dw'")
        columns = {row[0] for row in cur.fetchall()}
    assert not {"correo", "direccion", "comprador_id", "email", "telefono"} & columns


def test_every_foreign_key_of_the_facts_is_enforced(loaded_warehouse, conn):
    with conn.cursor() as cur:
        with pytest.raises(psycopg2.errors.ForeignKeyViolation):
            cur.execute("INSERT INTO dw.fact_actividad_producto (tiempo_sk, producto_sk, vendedor_sk, canal_sk) "
                        "VALUES (-99, -1, -1, -1)")
    conn.rollback()


def test_the_grain_is_a_primary_key(loaded_warehouse, conn):
    with conn.cursor() as cur:
        cur.execute("SELECT tiempo_sk, producto_sk, vendedor_sk, canal_sk FROM dw.fact_actividad_producto LIMIT 1")
        key = cur.fetchone()
        with pytest.raises(psycopg2.errors.UniqueViolation):
            cur.execute("INSERT INTO dw.fact_actividad_producto (tiempo_sk, producto_sk, vendedor_sk, canal_sk) "
                        "VALUES (%s, %s, %s, %s)", key)
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute("SELECT pedido_id, tiempo_sk FROM dw.fact_despachos LIMIT 1")
        pedido_id, tiempo_sk = cur.fetchone()
        with pytest.raises(psycopg2.errors.UniqueViolation):
            cur.execute("INSERT INTO dw.fact_despachos (pedido_id, tiempo_sk, vendedor_sk, canal_sk, mensajeria_sk, horas_despacho) "
                        "VALUES (%s, %s, -1, -1, -1, 1)", (pedido_id, tiempo_sk))
    conn.rollback()


def test_measures_cannot_be_negative(loaded_warehouse, conn):
    with conn.cursor() as cur:
        cur.execute("SELECT tiempo_sk FROM dw.dim_tiempo LIMIT 1")
        tiempo_sk = cur.fetchone()[0]
        with pytest.raises(psycopg2.errors.CheckViolation):
            cur.execute("INSERT INTO dw.fact_actividad_producto (tiempo_sk, producto_sk, vendedor_sk, canal_sk, visitas) "
                        "VALUES (%s, -1, -1, -1, -5)", (tiempo_sk,))
    conn.rollback()


def test_running_everything_twice_gives_identical_rows_and_stable_surrogate_keys(loaded_warehouse, conn, s3):
    first = table_snapshot(conn)
    assert run.run_all(s3=s3)["ok"]
    second = table_snapshot(conn)
    assert second == first
    assert first["fact_actividad_producto"][0] > 0 and first["fact_despachos"][0] > 0


def test_dimension_upsert_repairs_attributes_without_changing_the_surrogate_key(loaded_warehouse, conn, s3):
    with conn.cursor() as cur:
        cur.execute("SELECT producto_sk, nombre FROM dw.dim_producto WHERE producto_id = 1")
        sk, nombre = cur.fetchone()
        cur.execute("UPDATE dw.dim_producto SET nombre = 'tampered' WHERE producto_id = 1")
    conn.commit()
    load.load_dimensions(s3=s3)
    with conn.cursor() as cur:
        cur.execute("SELECT producto_sk, nombre FROM dw.dim_producto WHERE producto_id = 1")
        assert cur.fetchone() == (sk, nombre)
    conn.rollback()


def test_validation_fails_after_a_fact_row_is_lost_and_passes_after_reloading(loaded_warehouse, conn, s3):
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM dw.fact_actividad_producto WHERE (tiempo_sk, producto_sk, vendedor_sk, canal_sk) IN "
                "(SELECT tiempo_sk, producto_sk, vendedor_sk, canal_sk FROM dw.fact_actividad_producto "
                "WHERE monto > 0 LIMIT 1)"
            )
            cur.execute("DELETE FROM dw.fact_despachos WHERE pedido_id = (SELECT min(pedido_id) FROM dw.fact_despachos)")
        conn.commit()
        result = validate.validate(s3=s3, write_report=False)
        assert not result["ok"]
        failed = {c["name"] for c in result["checks"] if not c["ok"]}
        assert {"fact_actividad_producto.sum_monto", "fact_despachos.count"} <= failed
        assert run.main(["validate"]) == 1
    finally:
        load.load_facts(s3=s3)
    assert validate.validate(s3=s3, write_report=False)["ok"]
    assert run.main(["validate"]) == 0


def test_validation_report_is_written_to_the_lake(loaded_warehouse, s3):
    result = validate.validate(s3=s3)
    body = s3.get_object(Bucket="datalake", Key=validate.report_key(result["run_date"]))["Body"].read()
    saved = json.loads(body)
    assert saved["ok"] is True
    names = {c["name"] for c in saved["checks"]}
    assert {"dim_producto.rows", "fact_despachos.count", "fact_actividad_producto.sum_monto"} <= names


def test_dim_tiempo_is_a_gapless_calendar(loaded_warehouse, conn):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*), max(fecha) - min(fecha) + 1 FROM dw.dim_tiempo")
        rows, span = cur.fetchone()
    conn.rollback()
    assert rows == span
