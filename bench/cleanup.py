"""Creation and removal of the benchmark-owned objects. Every function refuses names that are not
benchmark names (`bench.names`), so a bug can never drop production data."""
from __future__ import annotations

import time

import boto3
import psycopg2
import pymongo
from botocore.client import Config
from botocore.exceptions import ClientError
from confluent_kafka.admin import AdminClient, NewTopic
from psycopg2 import sql

from bench import names
from bench.config import Endpoints


# --- PostgreSQL ---

def pg_connect(endpoints: Endpoints, dbname: str = "postgres"):
    return psycopg2.connect(host=endpoints.pg_host, port=endpoints.pg_port, dbname=dbname,
                            user=endpoints.pg_user, password=endpoints.pg_password, connect_timeout=10)


def postgres_database_exists(endpoints: Endpoints, name: str) -> bool:
    with pg_connect(endpoints) as conn, conn.cursor() as cur:
        cur.execute("select 1 from pg_database where datname = %s", (name,))
        return cur.fetchone() is not None


def drop_postgres_database(endpoints: Endpoints, name: str) -> None:
    names.ensure_bench_name("database", name)
    conn = pg_connect(endpoints)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name)))
    conn.close()


def create_postgres_database(endpoints: Endpoints, name: str) -> None:
    names.ensure_bench_name("database", name)
    conn = pg_connect(endpoints)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    conn.close()


# --- MongoDB ---

def mongo_client(endpoints: Endpoints) -> pymongo.MongoClient:
    return pymongo.MongoClient(endpoints.mongo_uri, serverSelectionTimeoutMS=10000)


def mongo_database_exists(endpoints: Endpoints, name: str) -> bool:
    client = mongo_client(endpoints)
    try:
        return name in client.list_database_names()
    finally:
        client.close()


def drop_mongo_database(endpoints: Endpoints, name: str) -> None:
    names.ensure_bench_name("database", name)
    client = mongo_client(endpoints)
    try:
        client.drop_database(name)
    finally:
        client.close()


# --- Kafka ---

def kafka_admin(endpoints: Endpoints) -> AdminClient:
    return AdminClient({"bootstrap.servers": endpoints.kafka_bootstrap})


def kafka_topic_exists(endpoints: Endpoints, topic: str) -> bool:
    return topic in kafka_admin(endpoints).list_topics(timeout=15).topics


def create_kafka_topic(endpoints: Endpoints, topic: str) -> None:
    names.ensure_bench_name("topic", topic)
    admin = kafka_admin(endpoints)
    for future in admin.create_topics([NewTopic(topic, num_partitions=1, replication_factor=1)]).values():
        future.result(timeout=30)
    _wait_for_topic(endpoints, topic, present=True)


def delete_kafka_topic(endpoints: Endpoints, topic: str) -> None:
    names.ensure_bench_name("topic", topic)
    if not kafka_topic_exists(endpoints, topic):
        return
    admin = kafka_admin(endpoints)
    for future in admin.delete_topics([topic], operation_timeout=30).values():
        future.result(timeout=60)
    _wait_for_topic(endpoints, topic, present=False)


def _wait_for_topic(endpoints: Endpoints, topic: str, present: bool, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while kafka_topic_exists(endpoints, topic) != present:
        if time.monotonic() > deadline:
            raise TimeoutError(f"topic {topic} did not become {'present' if present else 'absent'}")
        time.sleep(0.3)


# --- MinIO ---

def s3_client(endpoints: Endpoints):
    return boto3.client("s3", endpoint_url=endpoints.minio_endpoint, aws_access_key_id=endpoints.minio_user,
                        aws_secret_access_key=endpoints.minio_password, region_name="us-east-1",
                        config=Config(s3={"addressing_style": "path"}))


def list_keys(s3, bucket: str, prefix: str) -> list[str]:
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys += [item["Key"] for item in page.get("Contents", [])]
    return keys


def delete_prefix(s3, bucket: str, prefix: str) -> int:
    names.ensure_bench_name("prefix", prefix)
    keys = list_keys(s3, bucket, prefix)
    for start in range(0, len(keys), 1000):
        s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in keys[start:start + 1000]]})
    return len(keys)


# --- everything ---

def cleanup_all(endpoints: Endpoints) -> None:
    """Remove every benchmark object (safe to call when nothing exists)."""
    drop_postgres_database(endpoints, names.PG_DATABASE)
    drop_mongo_database(endpoints, names.MONGO_DATABASE)
    delete_kafka_topic(endpoints, names.KAFKA_TOPIC)
    try:
        delete_prefix(s3_client(endpoints), endpoints.bucket, names.LAKE_PREFIX)
    except ClientError as error:  # bucket missing: nothing to remove
        if error.response["Error"]["Code"] != "NoSuchBucket":
            raise


def leftovers(endpoints: Endpoints) -> dict:
    """What is still there after a cleanup (all falsy when the cleanup is complete)."""
    return {
        "postgresql_database": postgres_database_exists(endpoints, names.PG_DATABASE),
        "mongodb_database": mongo_database_exists(endpoints, names.MONGO_DATABASE),
        "kafka_topic": kafka_topic_exists(endpoints, names.KAFKA_TOPIC),
        "lake_objects": len(list_keys(s3_client(endpoints), endpoints.bucket, names.LAKE_PREFIX)),
    }
