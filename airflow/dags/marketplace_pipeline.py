"""Marketplace pipeline: raw -> curated -> star schema -> OLAP cube.

    run_quality >> load_dimensions >> load_facts >> validate_warehouse >> refresh_cube

Every task calls the same Python functions that can be run by hand (`python -m quality.run`,
`python -m dw.run ...`); the packages are mounted at /opt/airflow/quality and /opt/airflow/dw and
imported inside the tasks, so parsing the DAG stays cheap. Rerunning a day gives the same rows
(docs/decisions.md D-15, D-23), so retries and manual reruns are safe. Design: D-26.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task
from airflow.exceptions import AirflowFailException

DAG_DOC = """
**Pipeline of the marketplace data platform** (raw zone -> curated -> star schema -> cube).

| task | what it does |
|---|---|
| `run_quality` | rebuilds `curated/` and `rejected/` from all raw objects and writes the quality report |
| `load_dimensions` | creates the schema if needed and upserts the five dimensions (type 1) |
| `load_facts` | reloads both fact tables in one transaction |
| `validate_warehouse` | compares the warehouse with curated; **fails the task, and so the run, on any difference** |
| `refresh_cube` | applies `dw/sql/cube.sql` and refreshes the materialized view (concurrently) |

Trigger by hand: `airflow dags trigger marketplace_pipeline`. Details: README and docs/decisions.md (D-26 to D-28).
"""


def summarize_quality(report: dict) -> dict:
    """Small, XCom-friendly summary of the quality report. An entity without raw data stops the run:
    the load tasks would only fail later with a less clear message (NiFi may still be ingesting, so
    the task is retried)."""
    missing = [name for name, stats in report["entities"].items() if stats["status"] == "no_raw_data"]
    if missing:
        raise RuntimeError(f"no raw data yet for: {', '.join(missing)} (is the NiFi flow running?)")
    return {
        "run_date": report["run_date"],
        "raw_objects_read": report["raw_objects_read"],
        "entities": {name: {"accepted": s["rows_accepted"], "rejected": s["rows_rejected"]}
                     for name, s in report["entities"].items()},
    }


def ensure_valid(result: dict) -> dict:
    """Fail the task when the validation found a difference. AirflowFailException skips the retries:
    the same data would fail the same way, and a retry would hide the problem for several minutes."""
    failed = [c for c in result["checks"] if not c["ok"]]
    if failed:
        detail = "; ".join(f"{c['name']}: expected {c['expected']}, got {c['actual']}" for c in failed)
        raise AirflowFailException(f"Warehouse validation failed ({len(failed)} checks): {detail}")
    return {"run_date": result["run_date"], "checks": len(result["checks"]), "failed": 0}


@dag(
    dag_id="marketplace_pipeline",
    description="quality -> dimensions -> facts -> validation -> OLAP cube",
    schedule="@daily",
    start_date=pendulum.datetime(2026, 11, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
    dagrun_timeout=timedelta(hours=1),
    default_args={"owner": "grupo12", "retries": 2, "retry_delay": timedelta(minutes=1)},
    tags=["marketplace", "quality", "dw", "cube"],
    doc_md=DAG_DOC,
)
def marketplace_pipeline():
    @task
    def run_quality() -> dict:
        from quality import run as quality_run
        return summarize_quality(quality_run.run())

    @task
    def load_dimensions() -> dict:
        from dw import load
        return load.load_dimensions()

    @task
    def load_facts() -> dict:
        from dw import load
        return load.load_facts()

    @task
    def validate_warehouse() -> dict:
        from dw import validate
        return ensure_valid(validate.validate())

    @task
    def refresh_cube() -> dict:
        from dw import cube
        return cube.refresh_cube()

    run_quality() >> load_dimensions() >> load_facts() >> validate_warehouse() >> refresh_cube()


marketplace_pipeline()
