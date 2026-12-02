"""Data lake storage: put and get of Parquet objects in MinIO (S3 API) and, for context, on the local
filesystem of the container. The sample of every run is the transfer rate in MB/s (1 MB = 10^6 bytes)."""
from __future__ import annotations

import io
import os
import shutil
import tempfile

import numpy as np
import pandas as pd

from bench import cleanup, datagen, names, stats
from bench.config import BenchConfig, Endpoints
from bench.workloads.common import make_record


def make_parquet(cfg: BenchConfig) -> bytes:
    """One Parquet object (Snappy) with order-like columns: seeded, so the bytes are reproducible."""
    rng = np.random.default_rng(cfg.seed)
    n = cfg.lake_rows
    frame = pd.DataFrame({
        "pedido_id": np.arange(1, n + 1),
        "comprador_hash": rng.integers(0, 2**62, n),
        "categoria": rng.choice(datagen.CATEGORIES, n),
        "fecha": pd.Timestamp("2026-09-01") + pd.to_timedelta(rng.integers(0, 90 * 86400, n), unit="s"),
        "unidades": rng.integers(1, 5, n),
        "monto": np.round(rng.uniform(2, 900, n), 2),
    })
    out = io.BytesIO()
    frame.to_parquet(out, engine="pyarrow", compression="snappy", index=False)
    return out.getvalue()


def _rate(durations_ms: list[float], total_bytes: int) -> list[float]:
    return [stats.throughput(total_bytes / 1e6, ms / 1000) for ms in durations_ms]


def run(cfg: BenchConfig, endpoints: Endpoints, dataset: datagen.Dataset) -> list[dict]:
    payload = make_parquet(cfg)
    total = len(payload) * cfg.lake_objects
    base = {"objects": cfg.lake_objects, "object_bytes": len(payload), "rows_per_object": cfg.lake_rows,
            "items": cfg.lake_objects}
    records = []

    s3 = cleanup.s3_client(endpoints)
    keys = [f"{names.LAKE_PREFIX}parquet/part-{i:04d}.parquet" for i in range(cfg.lake_objects)]

    def minio_put():
        for key in keys:
            s3.put_object(Bucket=endpoints.bucket, Key=key, Body=payload)

    def minio_get():
        for key in keys:
            body = s3.get_object(Bucket=endpoints.bucket, Key=key)["Body"].read()
            if len(body) != len(payload):
                raise AssertionError(f"{key}: got {len(body)} bytes, expected {len(payload)}")

    folder = tempfile.mkdtemp(prefix="bench-lake-")
    paths = [os.path.join(folder, f"part-{i:04d}.parquet") for i in range(cfg.lake_objects)]

    def local_put():
        for path in paths:
            with open(path, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())

    def local_get():
        for path in paths:
            with open(path, "rb") as handle:
                if len(handle.read()) != len(payload):
                    raise AssertionError(f"{path}: wrong size")

    try:
        for engine, put, get, note in (
                ("minio", minio_put, minio_get, "S3 API over HTTP, MinIO on a Docker volume"),
                ("localfs", local_put, local_get, "container filesystem, fsync after each write, reads hit the OS page cache")):
            put_rate = _rate(stats.timed_repetitions(put, cfg.repetitions, cfg.warmup), total)
            get_rate = _rate(stats.timed_repetitions(get, cfg.repetitions, cfg.warmup), total)
            for workload, rate in (("lake_put", put_rate), ("lake_get", get_rate)):
                records.append(make_record(workload, engine, rate, unit="MB/s", better="higher", sample_kind="run",
                                           warmup=cfg.warmup, params={**base, "note": note}))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return records
