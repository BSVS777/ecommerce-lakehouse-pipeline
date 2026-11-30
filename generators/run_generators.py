"""One-shot loader: generates the seeded datasets and writes them to every source.

PostgreSQL (OLTP), MongoDB (catalog + reviews) and CSV (shipments). Safe to
re-run: every load is idempotent and the data depends only on SEED.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from config import Config
from dataset import build_all
from loaders import (
    CSV_COLUMNS,
    apply_schema,
    connect_mongo,
    connect_postgres,
    load_mongo,
    load_postgres,
    write_csv,
)


def write_csv_files(data: dict[str, list[dict]], csv_dir) -> dict[str, int]:
    return {
        name: write_csv(Path(csv_dir) / f"{name}.csv", data[name], CSV_COLUMNS[name]) for name in CSV_COLUMNS
    }


def _retry(action, attempts: int = 10, delay: float = 3.0):
    """Services report healthy before accepting every client, so retry briefly."""
    for attempt in range(1, attempts + 1):
        try:
            return action()
        except Exception as exc:  # noqa: BLE001 - any connection failure is retried
            if attempt == attempts:
                raise
            print(f"  waiting for service ({exc.__class__.__name__}), retry {attempt}/{attempts}", flush=True)
            time.sleep(delay)


def main() -> None:
    cfg = Config.from_env()
    csv_dir = os.getenv("CSV_DIR", "/data/csv")
    print(f"Generating data (seed={cfg.seed}, reference_date={cfg.reference_date})", flush=True)
    data = build_all(cfg)

    conn = _retry(connect_postgres)
    apply_schema(conn)
    print("PostgreSQL marketplace:", load_postgres(conn, data), flush=True)
    conn.close()

    client = _retry(connect_mongo)
    _retry(lambda: client.admin.command("ping"))
    print("MongoDB marketplace:", load_mongo(client[os.getenv("MONGO_DB", "marketplace")], data), flush=True)
    client.close()

    print(f"CSV in {csv_dir}:", write_csv_files(data, csv_dir), flush=True)


if __name__ == "__main__":
    main()
