"""MinIO (S3) client shared by the backup, restore and retention commands."""
from __future__ import annotations

import os

import boto3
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


def list_keys(s3, prefix: str) -> list[str]:
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        keys += [item["Key"] for item in page.get("Contents", [])]
    return sorted(keys)
