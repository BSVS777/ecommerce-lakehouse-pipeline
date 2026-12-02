import csv
import io
import json

import pytest

from bench import report
from bench.tests.test_schema import document, record


def doc():
    return document(
        record(workload="bulk_insert_orders", engine="postgresql", median=100.0, p95=120.0),
        record(workload="bulk_insert_orders", engine="mongodb", median=80.0, p95=90.0),
        record(workload="kafka_e2e_latency", engine="kafka", unit="ms", sample_kind="operation",
               params={}, median=4.0, p95=6.0, min=3.0, max=9.0, mean=4.5),
    )


def test_csv_has_one_row_per_result_with_a_header():
    rows = list(csv.DictReader(io.StringIO(report.to_csv(doc()))))
    assert [(r["workload"], r["engine"]) for r in rows] == [
        ("bulk_insert_orders", "postgresql"), ("bulk_insert_orders", "mongodb"), ("kafka_e2e_latency", "kafka")]
    assert float(rows[0]["median"]) == 100.0 and rows[0]["unit"] == "ms"
    assert set(rows[0]) >= {"workload", "engine", "unit", "better", "n", "warmup", "min", "median", "p95", "max", "mean"}


def test_markdown_table_lists_every_result_and_the_environment():
    text = report.to_markdown(doc())
    assert "| bulk_insert_orders | postgresql |" in text
    assert "| kafka_e2e_latency | kafka |" in text
    assert "Windows 11" in text and "16.4" in text
    assert text.count("\n|---") >= 1


def test_lookup_returns_a_field_and_fails_loudly_when_missing():
    assert report.lookup(doc(), "bulk_insert_orders", "mongodb", "median") == 80.0
    assert report.lookup(doc(), "bulk_insert_orders", "postgresql", "ops_per_s") == 10000.0  # 1000 items in 100 ms
    try:
        report.lookup(doc(), "nope", "postgresql", "median")
    except KeyError as error:
        assert "nope" in str(error)
    else:
        raise AssertionError("expected KeyError")


def test_write_outputs_creates_the_three_files(tmp_path):
    report.write_outputs(doc(), tmp_path)
    assert json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))["results"][0]["engine"] == "postgresql"
    assert (tmp_path / "results.csv").read_text(encoding="utf-8").startswith("workload,")
    assert "bulk_insert_orders" in (tmp_path / "results.md").read_text(encoding="utf-8")


def test_number_formatting_is_consistent():
    assert report.fmt_number(12345.678) == "12,346"
    assert report.fmt_number(512.4) == "512"
    assert report.fmt_number(42.46) == "42.5"
    assert report.fmt_number(3.14159) == "3.14"
    assert report.fmt_number(0.0123) == "0.012"


def test_lookup_reads_numeric_params_such_as_items():
    assert report.lookup(doc(), "bulk_insert_orders", "postgresql", "items") == 1000
    with pytest.raises(KeyError):
        report.lookup(doc(), "bulk_insert_orders", "postgresql", "no_such_param")
