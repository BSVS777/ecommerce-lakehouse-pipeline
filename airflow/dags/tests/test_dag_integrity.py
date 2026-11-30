"""DAG integrity tests. They run inside the Airflow container (nothing is executed, the DAG file is only parsed):

    docker compose exec airflow python -m pytest -q /opt/airflow/dags/tests
"""
import importlib
import sys
from pathlib import Path

import pytest
from airflow.exceptions import AirflowFailException
from airflow.models import DagBag

DAG_ID = "marketplace_pipeline"
DAGS_DIR = Path(__file__).resolve().parent.parent
EXPECTED_ORDER = ["run_quality", "load_dimensions", "load_facts", "validate_warehouse", "refresh_cube"]


@pytest.fixture(scope="module")
def dag_bag():
    return DagBag(dag_folder=str(DAGS_DIR), include_examples=False)


@pytest.fixture(scope="module")
def dag(dag_bag):
    return dag_bag.get_dag(DAG_ID)


def test_every_dag_file_imports_without_errors(dag_bag):
    assert dag_bag.import_errors == {}


def test_the_pipeline_dag_exists(dag):
    assert dag is not None


def test_the_tasks_are_the_expected_ones(dag):
    assert sorted(dag.task_ids) == sorted(EXPECTED_ORDER)


def test_the_tasks_run_in_a_single_chain_in_the_documented_order(dag):
    for upstream, downstream in zip(EXPECTED_ORDER, EXPECTED_ORDER[1:]):
        assert dag.get_task(upstream).downstream_task_ids == {downstream}, upstream
    assert dag.get_task(EXPECTED_ORDER[-1]).downstream_task_ids == set()
    assert [t.task_id for t in dag.topological_sort()] == EXPECTED_ORDER


def test_runs_do_not_pile_up_or_backfill(dag):
    assert dag.catchup is False
    assert dag.max_active_runs == 1


def test_the_dag_is_scheduled_daily_and_is_not_created_paused(dag):
    assert dag.schedule_interval == "@daily"
    assert dag.is_paused_upon_creation is False


def test_tasks_retry_on_failure(dag):
    assert dag.default_args["retries"] >= 1
    assert all(task.retries >= 1 for task in dag.tasks)


def test_the_dag_is_documented(dag):
    assert dag.doc_md and "validate_warehouse" in dag.doc_md
    assert dag.tags


def test_the_pipeline_packages_are_importable_from_the_airflow_environment():
    """The tasks import these lazily; a missing package or path would otherwise only show up at run time."""
    for module in ("quality.run", "dw.load", "dw.validate", "dw.cube", "pandas", "pyarrow", "boto3", "psycopg2"):
        importlib.import_module(module)


# --- the task logic that does not need a database -------------------------------------------------------

@pytest.fixture(scope="module")
def pipeline():
    sys.path.insert(0, str(DAGS_DIR))
    try:
        return importlib.import_module(DAG_ID)
    finally:
        sys.path.remove(str(DAGS_DIR))


def validation(*failed):
    checks = [{"name": "dim_tiempo.rows", "expected": 91, "actual": 91, "ok": True, "info": False}]
    checks += [{"name": name, "expected": 1, "actual": 2, "ok": False, "info": False} for name in failed]
    return {"run_date": "2026-11-30", "ok": not failed, "checks": checks}


def test_a_failed_validation_fails_the_task_without_retrying_and_names_the_checks(pipeline):
    with pytest.raises(AirflowFailException, match="fact_despachos.count"):
        pipeline.ensure_valid(validation("fact_despachos.count"))


def test_a_valid_validation_returns_a_small_summary(pipeline):
    assert pipeline.ensure_valid(validation()) == {"run_date": "2026-11-30", "checks": 1, "failed": 0}


def test_quality_summary_stops_when_an_entity_has_no_raw_data(pipeline):
    report = {"run_date": "2026-11-30", "raw_objects_read": 0,
              "entities": {"pedidos": {"status": "no_raw_data", "rows_accepted": 0, "rows_rejected": 0}}}
    with pytest.raises(RuntimeError, match="pedidos"):
        pipeline.summarize_quality(report)


def test_quality_summary_is_small_and_json_serializable(pipeline):
    report = {"run_date": "2026-11-30", "raw_objects_read": 12,
              "entities": {"pedidos": {"status": "ok", "rows_accepted": 10, "rows_rejected": 2, "rules": {"R02": 2}}}}
    summary = pipeline.summarize_quality(report)
    assert summary == {"run_date": "2026-11-30", "raw_objects_read": 12,
                       "entities": {"pedidos": {"accepted": 10, "rejected": 2}}}
