"""Sizes of the benchmark (all overridable with `BENCH_*` variables) and the service endpoints."""
from __future__ import annotations

import os
from dataclasses import dataclass, fields
from typing import Mapping

GROUP_SEED = 417230865  # sum of the team's student IDs, same as the data generators


@dataclass(frozen=True)
class BenchConfig:
    seed: int = GROUP_SEED
    # PostgreSQL vs MongoDB
    orders: int = 20000          # orders inserted by the bulk-insert workload (each has 1-3 lines)
    products: int = 5000         # catalog documents / rows
    lookups: int = 300           # point lookups per repetition (each one is a sample)
    updates: int = 300           # single-record updates per repetition (each one is a sample)
    # Events
    events: int = 20000          # events per ingestion repetition
    latency_events: int = 300    # produce -> consume round trips per repetition
    # Lake
    lake_rows: int = 200000      # rows in each Parquet object
    lake_objects: int = 5        # Parquet objects written and read per repetition
    # Method
    repetitions: int = 7
    warmup: int = 2

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if field.name == "warmup":
                if value < 0:
                    raise ValueError("warmup must be zero or more")
            elif field.name != "seed" and value <= 0:
                raise ValueError(f"{field.name} must be positive")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "BenchConfig":
        env = os.environ if env is None else env
        overrides = {}
        for field in fields(cls):
            raw = env.get("SEED" if field.name == "seed" else f"BENCH_{field.name.upper()}")
            if raw not in (None, ""):
                overrides[field.name] = int(raw)
        return cls(**overrides)

    @classmethod
    def tiny(cls) -> "BenchConfig":
        """Smoke-test sizes: seconds, not minutes."""
        return cls(orders=300, products=100, lookups=20, updates=20, events=200, latency_events=20,
                   lake_rows=2000, lake_objects=2, repetitions=2, warmup=1)


@dataclass(frozen=True)
class Endpoints:
    pg_host: str = "postgres"
    pg_port: int = 5432
    pg_user: str = "postgres"
    pg_password: str = "postgres_dev"
    mongo_host: str = "mongo"
    mongo_port: int = 27017
    mongo_user: str = "mongo"
    mongo_password: str = "mongo_dev"
    kafka_bootstrap: str = "kafka:9092"
    minio_endpoint: str = "http://minio:9000"
    minio_user: str = "minioadmin"
    minio_password: str = "minioadmin_dev"
    bucket: str = "datalake"

    @property
    def mongo_uri(self) -> str:
        return f"mongodb://{self.mongo_user}:{self.mongo_password}@{self.mongo_host}:{self.mongo_port}/?authSource=admin"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Endpoints":
        env = os.environ if env is None else env
        names = {
            "pg_host": "PG_HOST", "pg_port": "PG_PORT", "pg_user": "PG_ADMIN_USER", "pg_password": "PG_ADMIN_PASSWORD",
            "mongo_host": "MONGO_HOST", "mongo_port": "MONGO_PORT", "mongo_user": "MONGO_USER",
            "mongo_password": "MONGO_PASSWORD", "kafka_bootstrap": "KAFKA_BOOTSTRAP",
            "minio_endpoint": "MINIO_ENDPOINT", "minio_user": "MINIO_ROOT_USER",
            "minio_password": "MINIO_ROOT_PASSWORD", "bucket": "LAKE_BUCKET",
        }
        overrides = {}
        for attr, var in names.items():
            raw = env.get(var)
            if raw not in (None, ""):
                overrides[attr] = int(raw) if attr.endswith("_port") else raw
        return cls(**overrides)
