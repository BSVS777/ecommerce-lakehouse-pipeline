"""Runs the whole benchmark at tiny sizes against the real services and checks that it leaves nothing
behind and never touches production data. Needs the stack up (`docker compose up -d`)."""
import os

import psycopg2
import pymongo
import pytest

from bench import catalog, cleanup, names, run, schema
from bench.config import BenchConfig, Endpoints

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def endpoints():
    return Endpoints.from_env(os.environ)


def production_counts(endpoints):
    """Row/document/object counts of production objects that the benchmark must never change."""
    with psycopg2.connect(host=endpoints.pg_host, port=endpoints.pg_port, dbname="marketplace",
                          user=endpoints.pg_user, password=endpoints.pg_password) as conn, conn.cursor() as cur:
        cur.execute("select count(*) from public.pedidos")
        pedidos = cur.fetchone()[0]
    mongo = pymongo.MongoClient(endpoints.mongo_uri)
    catalogo = mongo["marketplace"]["catalogo"].count_documents({})
    mongo.close()
    s3 = cleanup.s3_client(endpoints)
    raw = len(cleanup.list_keys(s3, endpoints.bucket, "raw/"))
    return {"pedidos": pedidos, "catalogo": catalogo, "raw_objects_floor": raw}


@pytest.fixture(scope="module")
def tiny_run(endpoints, tmp_path_factory):
    before = production_counts(endpoints)
    out = tmp_path_factory.mktemp("bench-out")
    doc = run.run(BenchConfig.tiny(), endpoints=endpoints, out_dir=out, env=dict(os.environ))
    return before, doc, out


def test_document_is_valid_and_has_every_workload(tiny_run):
    _, doc, _ = tiny_run
    assert schema.validate_document(doc) == []
    assert {(r["workload"], r["engine"]) for r in doc["results"]} == set(catalog.all_expected())


def test_engines_agree_on_the_answers(tiny_run):
    """The benchmark verifies that both engines return the same totals and counts (otherwise it raises)."""
    _, doc, _ = tiny_run
    by_key = {(r["workload"], r["engine"]): r for r in doc["results"]}
    for workload in ("aggregation_category_month", "catalog_attr_query"):
        assert by_key[(workload, "postgresql")]["params"]["result_rows"] == by_key[(workload, "mongodb")]["params"]["result_rows"]


def test_environment_and_versions_are_recorded(tiny_run):
    _, doc, _ = tiny_run
    env = doc["meta"]["environment"]
    assert env["docker_cpus"] >= 1 and env["docker_memory_gb"] > 0
    assert env["versions"]["postgresql"] and env["versions"]["mongodb"]


def test_output_files_are_written(tiny_run):
    _, _, out = tiny_run
    assert {p.name for p in out.iterdir()} == {"results.json", "results.csv", "results.md"}


def test_nothing_is_left_behind(tiny_run, endpoints):
    assert cleanup.leftovers(endpoints) == {"postgresql_database": False, "mongodb_database": False,
                                            "kafka_topic": False, "lake_objects": 0}


def test_production_data_is_untouched(tiny_run, endpoints):
    before, _, _ = tiny_run
    after = production_counts(endpoints)
    assert after["pedidos"] == before["pedidos"]
    assert after["catalogo"] == before["catalogo"]
    assert after["raw_objects_floor"] >= before["raw_objects_floor"]  # NiFi keeps writing raw; nothing is removed


def test_cleanup_is_idempotent_and_refuses_production_names(endpoints):
    cleanup.cleanup_all(endpoints)
    cleanup.cleanup_all(endpoints)
    with pytest.raises(ValueError):
        cleanup.drop_postgres_database(endpoints, "marketplace")
    assert names.PG_DATABASE == "bench"
