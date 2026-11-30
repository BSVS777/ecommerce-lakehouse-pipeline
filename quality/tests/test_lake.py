"""Path builders and the idempotent write helper."""
import io

import pandas as pd

from quality import lake


def test_curated_key_is_hive_partitioned_by_date():
    assert lake.curated_key("pedidos", "2026-11-30") == "curated/pedidos/fecha=2026-11-30/part-0000.parquet"


def test_curated_key_of_a_reference_entity_has_no_partition():
    assert lake.curated_key("categorias", None) == "curated/categorias/part-0000.parquet"


def test_rejected_and_report_keys_are_partitioned_by_run_date():
    assert lake.rejected_key("pedidos", "2026-11-30") == "rejected/pedidos/fecha=2026-11-30/part-0000.parquet"
    assert lake.report_key("2026-11-30") == "reports/quality/fecha=2026-11-30/quality_report.json"


def test_raw_prefix_follows_the_ingestion_convention():
    assert lake.raw_prefix("postgres", "pedidos") == "raw/postgres/pedidos/"


def test_replace_prefix_writes_new_objects_and_removes_stale_ones(fake_s3):
    fake_s3.store["curated/x/fecha=2026-01-01/part-0000.parquet"] = b"old"
    fake_s3.store["curated/x/fecha=2026-01-02/part-0000.parquet"] = b"old2"
    fake_s3.store["curated/other/part-0000.parquet"] = b"keep"
    lake.replace_prefix(fake_s3, "curated/x/", {"curated/x/fecha=2026-01-02/part-0000.parquet": b"new"})
    assert fake_s3.store["curated/x/fecha=2026-01-02/part-0000.parquet"] == b"new"
    assert "curated/x/fecha=2026-01-01/part-0000.parquet" not in fake_s3.store
    assert fake_s3.store["curated/other/part-0000.parquet"] == b"keep"


def test_replace_prefix_with_nothing_clears_the_prefix(fake_s3):
    fake_s3.store["rejected/x/fecha=2026-01-01/part-0000.parquet"] = b"old"
    lake.replace_prefix(fake_s3, "rejected/x/", {})
    assert not fake_s3.store


def test_parquet_round_trip_preserves_values_and_types():
    df = pd.DataFrame({"id": pd.array([1, None], dtype="Int64"), "ts": pd.to_datetime(["2026-11-30", None]),
                       "tags": [["a"], ["b", "c"]]})
    back = pd.read_parquet(io.BytesIO(lake.to_parquet_bytes(df)))
    assert back["id"].isna().tolist() == [False, True]
    assert back["ts"].dtype.kind == "M"
    assert list(back["tags"].iloc[1]) == ["b", "c"]


def test_read_raw_returns_rows_in_object_order_with_provenance(fake_s3):
    fake_s3.store["raw/kafka/clickstream/fecha=2026-11-30/clickstream_b.json"] = b'{"event_id": "b"}\n{"event_id": "c"}\n'
    fake_s3.store["raw/kafka/clickstream/fecha=2026-11-29/clickstream_a.json"] = b'{"event_id": "a"}\n'
    raw, objects = lake.read_raw(fake_s3, "kafka", "clickstream")
    assert raw["event_id"].tolist() == ["a", "b", "c"]
    assert raw["_raw_seq"].tolist() == [0, 1, 2]
    assert objects == 2
    assert raw["_raw_object"].iloc[0].endswith("clickstream_a.json")
