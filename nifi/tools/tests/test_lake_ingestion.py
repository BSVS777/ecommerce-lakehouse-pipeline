"""Integration tests: the NiFi flows must have landed every source in the raw zone.

Needs the whole stack up and `nifi-init` finished. Run from the repository root:

    docker compose run --rm --build lake-tests
"""
import csv
import json
import os
import re
import time
from datetime import datetime, timezone

import boto3
import psycopg2
import pytest
from botocore.client import Config

pytestmark = pytest.mark.integration

BUCKET = os.environ.get("LAKE_BUCKET", "datalake")
TABLES = ["categorias", "vendedores", "compradores", "productos", "pedidos", "detalle_pedido", "pagos"]
CSV_FILES = ["envios", "mensajerias"]
KEY_PATTERN = re.compile(
    r"^raw/(postgres|mongo|csv|kafka)/(?P<entity>[a-z_]+)/fecha=(?P<fecha>\d{4}-\d{2}-\d{2})/"
    r"(?P=entity)_[0-9A-Za-z_-]+\.json$"
)
FIRST_LOAD_TIMEOUT = int(os.environ.get("LAKE_TEST_TIMEOUT", "300"))
INCREMENTAL_TIMEOUT = 150
QUIET_PERIOD = 50  # longer than the PostgreSQL schedule (30 s) plus a margin


@pytest.fixture(scope="session")
def s3():
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("MINIO_ENDPOINT", "http://minio:9000"),
        aws_access_key_id=os.environ.get("MINIO_ROOT_USER", "minioadmin"),
        aws_secret_access_key=os.environ.get("MINIO_ROOT_PASSWORD", "minioadmin_dev"),
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


@pytest.fixture(scope="session")
def pg():
    connection = psycopg2.connect(
        host=os.environ.get("MARKETPLACE_DB_HOST", "postgres"),
        dbname="marketplace",
        user=os.environ.get("MARKETPLACE_DB_USER", "marketplace"),
        password=os.environ.get("MARKETPLACE_DB_PASSWORD", "marketplace_dev"),
    )
    connection.autocommit = True
    yield connection
    connection.close()


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def list_keys(s3, source: str, entity: str) -> list[str]:
    prefix = f"raw/{source}/{entity}/"
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys += [item["Key"] for item in page.get("Contents", [])]
    return sorted(keys)


def wait_for(predicate, timeout: int, interval: int = 5, what: str = "condition"):
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout}s waiting for {what}")
        time.sleep(interval)


def read_lines(s3, key: str) -> list[dict]:
    body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode("utf-8")
    lines = [line for line in body.split("\n") if line.strip()]
    return [json.loads(line) for line in lines]


def read_all(s3, source: str, entity: str) -> list[dict]:
    return [row for key in list_keys(s3, source, entity) for row in read_lines(s3, key)]


ENTITIES = (
    [("postgres", table) for table in TABLES]
    + [("mongo", "catalogo"), ("mongo", "resenas")]
    + [("csv", name) for name in CSV_FILES]
    + [("kafka", "clickstream")]
)


@pytest.mark.parametrize("source,entity", ENTITIES)
def test_source_lands_in_raw_with_course_path_convention(s3, source, entity):
    keys = wait_for(lambda: list_keys(s3, source, entity), FIRST_LOAD_TIMEOUT, what=f"raw/{source}/{entity}")
    for key in keys:
        match = KEY_PATTERN.match(key)
        assert match, f"key does not follow the convention: {key}"
        assert match["entity"] == entity
        assert key.startswith(f"raw/{source}/")
    assert any(f"/fecha={today()}/" in key for key in keys), "no object under today's ingestion date"


@pytest.mark.parametrize("source,entity", ENTITIES)
def test_objects_are_json_lines(s3, source, entity):
    wait_for(lambda: list_keys(s3, source, entity), FIRST_LOAD_TIMEOUT, what=f"raw/{source}/{entity}")
    for key in list_keys(s3, source, entity)[:3]:
        rows = read_lines(s3, key)
        assert rows, f"empty object: {key}"
        assert all(isinstance(row, dict) for row in rows)


@pytest.mark.parametrize("table", TABLES)
def test_postgres_first_run_extracts_every_row(s3, pg, table):
    with pg.cursor() as cursor:
        cursor.execute(f"select count(*) from {table}")
        expected = cursor.fetchone()[0]
    wait_for(lambda: list_keys(s3, "postgres", table), FIRST_LOAD_TIMEOUT, what=f"postgres/{table}")
    ids = {row["id"] for row in read_all(s3, "postgres", table)}
    assert len(ids) == expected


@pytest.mark.parametrize("collection", ["catalogo", "resenas"])
def test_mongo_full_extraction_matches_collection_size(s3, collection):
    from pymongo import MongoClient

    client = MongoClient(
        host=os.environ.get("MONGO_HOST", "mongo"),
        username=os.environ.get("MONGO_USER", "mongo"),
        password=os.environ.get("MONGO_PASSWORD", "mongo_dev"),
        authSource="admin",
    )
    expected = client["marketplace"][collection].count_documents({})
    wait_for(lambda: list_keys(s3, "mongo", collection), FIRST_LOAD_TIMEOUT, what=f"mongo/{collection}")
    first_snapshot = read_lines(s3, list_keys(s3, "mongo", collection)[0])
    assert len(first_snapshot) == expected


@pytest.mark.parametrize("name", CSV_FILES)
def test_csv_rows_match_source_file(s3, name):
    with open(f"/data/csv/{name}.csv", newline="", encoding="utf-8") as handle:
        expected = sum(1 for _ in csv.DictReader(handle))
    wait_for(lambda: list_keys(s3, "csv", name), FIRST_LOAD_TIMEOUT, what=f"csv/{name}")
    assert len(read_lines(s3, list_keys(s3, "csv", name)[0])) == expected


def test_kafka_events_are_batched_into_micro_batches(s3):
    keys = wait_for(lambda: list_keys(s3, "kafka", "clickstream"), FIRST_LOAD_TIMEOUT, what="kafka/clickstream")
    rows = read_lines(s3, keys[0])
    assert {"event_id", "tipo", "producto_id", "ts"} <= set(rows[0])
    assert len(rows) >= 100, "a micro-batch must hold many events, not one per object"


def test_postgres_second_run_is_incremental(s3, pg):
    keys_before = set(wait_for(lambda: list_keys(s3, "postgres", "pedidos"), FIRST_LOAD_TIMEOUT, what="baseline"))
    total_rows = len(read_all(s3, "postgres", "pedidos"))
    assert total_rows >= 1000

    # Bump updated_at past anything already extracted (never moves it backwards).
    with pg.cursor() as cursor:
        cursor.execute(
            "update pedidos set updated_at = greatest(now() at time zone 'utc', "
            "(select max(updated_at) from pedidos) + interval '1 second') where id = 1"
        )

    def new_keys():
        return sorted(set(list_keys(s3, "postgres", "pedidos")) - keys_before)

    created = wait_for(new_keys, INCREMENTAL_TIMEOUT, what="a new pedidos object after the update")
    rows = [row for key in created for row in read_lines(s3, key)]
    assert 1 in {row["id"] for row in rows}
    assert len(rows) <= 5, f"incremental run re-extracted {len(rows)} rows instead of the changed one"
    assert len(rows) < total_rows


def test_postgres_run_without_changes_writes_nothing(s3):
    settled = set(wait_for(lambda: list_keys(s3, "postgres", "pedidos"), FIRST_LOAD_TIMEOUT, what="pedidos objects"))
    time.sleep(QUIET_PERIOD)
    assert set(list_keys(s3, "postgres", "pedidos")) == settled
