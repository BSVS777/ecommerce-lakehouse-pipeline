"""Benchmark runner: `python -m bench.run` (full run, writes docs/benchmarks/results.*),
`--only pg_mongo,events,lake` for a subset, `--tiny` for the smoke-test sizes, `--out DIR` to choose where to write.

Everything the run creates (database `bench` in PostgreSQL and MongoDB, topic `bench-events`, MinIO prefix
`bench/`) is removed before it starts (leftovers of a crashed run) and again when it ends.
"""
from __future__ import annotations

import argparse
import os
import platform
import sys
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Callable, Mapping

import pymongo

from bench import catalog, cleanup, datagen, names, report, schema
from bench.config import BenchConfig, Endpoints
from bench.workloads import events, lake, pg_mongo

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "docs" / "benchmarks"
GROUP_RUNNERS = {"pg_mongo": pg_mongo.run, "events": events.run, "lake": lake.run}


def parse_meminfo(text: str) -> float:
    """RAM visible to the container (the Docker VM on Windows and macOS), in GB with one decimal."""
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            return round(int(line.split()[1]) / 1024 / 1024, 1)
    raise ValueError("MemTotal not found")


def _memory_gb() -> float:
    try:
        return parse_meminfo(Path("/proc/meminfo").read_text())
    except (OSError, ValueError):
        return 0.0


def _package_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "unknown"


def server_versions(endpoints: Endpoints, env: Mapping[str, str]) -> dict:
    with cleanup.pg_connect(endpoints) as conn, conn.cursor() as cur:
        cur.execute("show server_version")
        postgresql = cur.fetchone()[0].split()[0]
    client = pymongo.MongoClient(endpoints.mongo_uri, serverSelectionTimeoutMS=10000)
    try:
        mongodb = client.server_info()["version"]
    finally:
        client.close()
    # Kafka and MinIO do not report their version over their client protocols: the compose file passes the image tag.
    return {"postgresql": postgresql, "mongodb": mongodb,
            "kafka": env.get("BENCH_KAFKA_VERSION") or "unknown", "minio": env.get("BENCH_MINIO_VERSION") or "unknown"}


def environment(endpoints: Endpoints, env: Mapping[str, str]) -> dict:
    return {
        "host_os": env.get("BENCH_HOST_OS") or "unknown",
        "platform": platform.platform(),
        "python": platform.python_version(),
        "docker_cpus": os.cpu_count() or 1,
        "docker_memory_gb": _memory_gb(),
        "versions": server_versions(endpoints, env),
        "clients": {name: _package_version(name) for name in
                    ("psycopg2-binary", "pymongo", "confluent-kafka", "boto3", "pyarrow")},
    }


def build_document(cfg: BenchConfig, env_info: dict, results: list[dict], duration_s: float) -> dict:
    return {
        "schema_version": schema.SCHEMA_VERSION,
        "meta": {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "seed": cfg.seed,
                 "duration_s": round(duration_s, 1),
                 "config": {k: v for k, v in vars(cfg).items() if k != "seed"}, "environment": env_info},
        "results": results,
    }


def run(cfg: BenchConfig, endpoints: Endpoints | None = None, only: list[str] | None = None,
        out_dir: Path | None = None, env: Mapping[str, str] | None = None,
        progress: Callable[[str], None] = lambda _: None) -> dict:
    """Run the selected groups, clean up, validate and (when `out_dir` is given) write the result files."""
    endpoints = endpoints or Endpoints.from_env()
    env = os.environ if env is None else env
    groups = only or list(GROUP_RUNNERS)
    unknown = set(groups) - set(GROUP_RUNNERS)
    if unknown:
        raise ValueError(f"unknown groups {sorted(unknown)}; choose from {sorted(GROUP_RUNNERS)}")

    started = time.perf_counter()
    cleanup.cleanup_all(endpoints)  # leftovers of a crashed run
    try:
        cleanup.create_postgres_database(endpoints, names.PG_DATABASE)
        dataset = datagen.make_dataset(cfg)
        results: list[dict] = []
        for group in groups:
            progress(f"running {group} ...")
            group_start = time.perf_counter()
            results += GROUP_RUNNERS[group](cfg, endpoints, dataset)
            progress(f"  {group} done in {time.perf_counter() - group_start:.0f} s")
    finally:
        cleanup.cleanup_all(endpoints)
    left = cleanup.leftovers(endpoints)
    if any(left.values()):
        raise RuntimeError(f"cleanup left benchmark objects behind: {left}")

    doc = build_document(cfg, environment(endpoints, env), results, time.perf_counter() - started)
    errors = schema.validate_document(doc)
    if errors:
        raise RuntimeError("invalid results document: " + "; ".join(errors))
    if out_dir is not None:
        report.write_outputs(doc, out_dir)
    return doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help=f"comma-separated groups: {', '.join(GROUP_RUNNERS)} (default: all)")
    parser.add_argument("--tiny", action="store_true", help="smoke-test sizes (seconds)")
    parser.add_argument("--out", type=Path, help=f"where to write results.json/csv/md (default {DEFAULT_OUT} for a full run)")
    parser.add_argument("--no-write", action="store_true", help="print only, write nothing")
    args = parser.parse_args(argv)

    cfg = BenchConfig.tiny() if args.tiny else BenchConfig.from_env()
    only = [g.strip() for g in args.only.split(",")] if args.only else None
    out = None if args.no_write else args.out or (DEFAULT_OUT if only is None and not args.tiny else None)
    print(f"benchmark: {cfg}", flush=True)
    doc = run(cfg, only=only, out_dir=out, progress=lambda m: print(m, flush=True))
    print(report.to_markdown(doc))
    print(f"finished in {doc['meta']['duration_s']:.0f} s; " + (f"results written to {out}" if out else "nothing written"))
    expected = set(catalog.all_expected())
    missing = expected - {(r["workload"], r["engine"]) for r in doc["results"]} if only is None else set()
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
