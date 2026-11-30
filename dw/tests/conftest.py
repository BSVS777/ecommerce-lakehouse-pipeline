"""Fixtures for the integration tests (PostgreSQL `dw` + curated zone in MinIO)."""
import pytest

from dw import db


def pytest_collection_modifyitems(items):
    """Everything in test_integration.py needs the running stack."""
    for item in items:
        if item.module.__name__.endswith("test_integration"):
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def s3():
    from quality import lake
    return lake.make_client()


@pytest.fixture
def conn():
    connection = db.connect()
    yield connection
    connection.rollback()
    connection.close()


@pytest.fixture(scope="session")
def loaded_warehouse(s3):
    """The whole pipeline once, so tests can look at a loaded warehouse."""
    from dw import run
    assert run.run_all(s3=s3)["ok"], "validation failed after a clean load"
    return True


def table_snapshot(connection):
    """Row counts, key sums and a content hash per table: what idempotency must preserve."""
    snapshot = {}
    with connection.cursor() as cur:
        for table in db.DIMENSIONS:
            key = f"{table[4:]}_sk"
            cur.execute(f"SELECT count(*), sum({key}), md5(string_agg(t::text, '|' ORDER BY {key})) FROM dw.{table} t")
            snapshot[table] = cur.fetchone()
        cur.execute(
            "SELECT count(*), sum(visitas), sum(unidades), sum(monto), "
            "md5(string_agg(t::text, '|' ORDER BY tiempo_sk, producto_sk, vendedor_sk, canal_sk)) "
            "FROM dw.fact_actividad_producto t"
        )
        snapshot["fact_actividad_producto"] = cur.fetchone()
        cur.execute(
            "SELECT count(*), sum(despachos), sum(horas_despacho), "
            "md5(string_agg(t::text, '|' ORDER BY pedido_id)) FROM dw.fact_despachos t"
        )
        snapshot["fact_despachos"] = cur.fetchone()
    connection.rollback()
    return snapshot
