"""Everything that touches the MinIO data lake: path builders, reading raw,
writing Parquet and replacing a prefix idempotently."""
from __future__ import annotations

import io
import json
import os

import boto3
import pandas as pd
from botocore.client import Config

BUCKET = os.environ.get("LAKE_BUCKET", "datalake")


def make_client():
    """S3 client for MinIO; endpoint and credentials come from the environment."""
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("MINIO_ENDPOINT", "http://minio:9000"),
        aws_access_key_id=os.environ.get("MINIO_ROOT_USER", "minioadmin"),
        aws_secret_access_key=os.environ.get("MINIO_ROOT_PASSWORD", "minioadmin_dev"),
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


# --- paths (ISO dates, Hive-style `fecha=` partitions: see docs/decisions.md D-07) ---

def raw_prefix(source: str, entity: str) -> str:
    return f"raw/{source}/{entity}/"


def curated_prefix(entity: str) -> str:
    return f"curated/{entity}/"


def rejected_prefix(entity: str) -> str:
    return f"rejected/{entity}/"


def curated_key(entity: str, fecha: str | None) -> str:
    """`fecha` is the business date; None for small reference entities (one file)."""
    if fecha is None:
        return f"curated/{entity}/part-0000.parquet"
    return f"curated/{entity}/fecha={fecha}/part-0000.parquet"


def rejected_key(entity: str, run_date: str) -> str:
    return f"rejected/{entity}/fecha={run_date}/part-0000.parquet"


def report_key(run_date: str) -> str:
    return f"reports/quality/fecha={run_date}/quality_report.json"


# --- S3 helpers ---

def list_keys(s3, prefix: str) -> list[str]:
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys += [item["Key"] for item in page.get("Contents", [])]
    return sorted(keys)


def replace_prefix(s3, prefix: str, objects: dict[str, bytes], content_type: str = "application/octet-stream") -> None:
    """Make `prefix` hold exactly `objects`: write them (same key = overwrite), then
    delete what is left from earlier runs. Re-running with the same objects is a no-op
    in effect, and readers never see an empty prefix in between."""
    for key, body in objects.items():
        s3.put_object(Bucket=BUCKET, Key=key, Body=body, ContentType=content_type)
    stale = [k for k in list_keys(s3, prefix) if k not in objects]
    for start in range(0, len(stale), 1000):
        batch = [{"Key": k} for k in stale[start:start + 1000]]
        s3.delete_objects(Bucket=BUCKET, Delete={"Objects": batch})


def to_parquet_bytes(df: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    df.to_parquet(buffer, index=False, engine="pyarrow", compression="snappy")
    return buffer.getvalue()


# --- raw / curated / rejected readers ---

def read_raw(s3, source: str, entity: str) -> tuple[pd.DataFrame, int]:
    """All raw JSON Lines objects of an entity in key order (= ingestion order).
    Adds `_raw_seq` (global row order) and `_raw_object` (origin key)."""
    keys = list_keys(s3, raw_prefix(source, entity))
    records, origins = [], []
    for key in keys:
        body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode("utf-8")
        lines = [json.loads(line) for line in body.splitlines() if line.strip()]
        records += lines
        origins += [key] * len(lines)
    df = pd.DataFrame.from_records(records)
    df["_raw_seq"] = range(len(df))
    df["_raw_object"] = origins
    return df, len(keys)


def _read_zone(s3, prefix: str) -> pd.DataFrame | None:
    keys = list_keys(s3, prefix)
    if not keys:
        return None
    frames = [pd.read_parquet(io.BytesIO(s3.get_object(Bucket=BUCKET, Key=k)["Body"].read())) for k in keys]
    return pd.concat(frames, ignore_index=True)


def read_curated(s3, entity: str) -> pd.DataFrame:
    """Whole curated entity (all partitions). Raises LookupError when it has not been produced yet."""
    df = _read_zone(s3, curated_prefix(entity))
    if df is None:
        raise LookupError(f"curated/{entity}/ is empty: run the quality stage for '{entity}' first")
    return df


def read_rejected(s3, entity: str) -> pd.DataFrame:
    df = _read_zone(s3, rejected_prefix(entity))
    return pd.DataFrame() if df is None else df
