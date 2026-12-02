"""The workloads of each group and the engines they run on (the integration test and the committed
results must contain exactly this set)."""
from __future__ import annotations

GROUPS: dict[str, list[tuple[str, str]]] = {
    "pg_mongo": [
        (workload, engine)
        for workload in ("bulk_insert_orders", "point_lookup", "aggregation_category_month",
                         "catalog_attr_query", "update_single")
        for engine in ("postgresql", "mongodb")
    ],
    "events": [
        ("event_ingest", "kafka"), ("event_ingest", "postgresql"), ("event_ingest", "mongodb"),
        ("kafka_e2e_latency", "kafka"),
    ],
    "lake": [
        (workload, engine) for workload in ("lake_put", "lake_get") for engine in ("minio", "localfs")
    ],
}


def all_expected() -> list[tuple[str, str]]:
    return [pair for group in GROUPS.values() for pair in group]
