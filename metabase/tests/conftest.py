"""Fixtures of the integration tests: they need Metabase provisioned (`metabase-init`) and the
warehouse loaded with the cube built (quality + dw + cube, or one run of the Airflow DAG)."""
import os

import psycopg2
import pytest

from metabase import definitions, provision
from metabase.client import MetabaseClient


@pytest.fixture(scope="session")
def defs():
    return definitions.load()


@pytest.fixture(scope="session")
def config():
    return provision.Config.from_env(os.environ)


@pytest.fixture(scope="session")
def mb(config):
    """Client logged in as the Metabase admin (the instance must already be provisioned)."""
    client = MetabaseClient(config.url)
    client.wait_until_healthy(timeout=120)
    client.session = client.post("/api/session", json={"username": config.admin_email,
                                                         "password": config.admin_password})["id"]
    return client


@pytest.fixture(scope="session")
def bi_connection(config):
    """Connection to the warehouse as the read-only role, the same one Metabase uses."""
    connection = psycopg2.connect(host=config.dw_host, port=config.dw_port, dbname=config.dw_name,
                                  user=config.bi_user, password=config.bi_password, connect_timeout=10)
    connection.autocommit = True
    yield connection
    connection.close()


@pytest.fixture(scope="session")
def warehouse_ready(bi_connection):
    """Skip with a clear reason when the warehouse or the cube is not built yet."""
    with bi_connection.cursor() as cur:
        cur.execute("SELECT to_regclass('dw.mv_despachos_mes') IS NOT NULL AND to_regclass('dw.v_cubo_embudo_cube') IS NOT NULL")
        ready = cur.fetchone()[0]
    if not ready:
        pytest.skip("the cube is not built: run quality, dw and `python -m dw.run cube` first")
