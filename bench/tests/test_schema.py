import copy

from bench import schema


def record(**overrides):
    base = {"workload": "bulk_insert_orders", "engine": "postgresql", "unit": "ms", "better": "lower",
            "sample_kind": "run", "n": 5, "warmup": 1, "min": 1.0, "median": 2.0, "p95": 3.0, "mean": 2.1,
            "max": 3.5, "params": {"items": 1000}}
    base.update(overrides)
    return base


def document(*records):
    return {"schema_version": schema.SCHEMA_VERSION, "meta": {
        "generated_at": "2026-12-02T10:00:00Z", "seed": 417230865, "duration_s": 12.5,
        "config": {"orders": 1000},
        "environment": {"host_os": "Windows 11", "platform": "Linux", "python": "3.12", "docker_cpus": 8,
                        "docker_memory_gb": 7.6,
                        "versions": {"postgresql": "16.4", "mongodb": "7.0", "kafka": "3.8.1", "minio": "2025.4.22"}}},
        "results": list(records) or [record()]}


def test_valid_document_has_no_errors():
    assert schema.validate_document(document(record(), record(engine="mongodb"))) == []


def test_missing_top_level_keys_are_reported():
    errors = schema.validate_document({"results": []})
    assert any("schema_version" in e for e in errors)
    assert any("meta" in e for e in errors)


def test_missing_environment_field_is_reported():
    doc = document()
    del doc["meta"]["environment"]["docker_cpus"]
    assert any("docker_cpus" in e for e in schema.validate_document(doc))


def test_record_field_problems_are_reported():
    assert any("median" in e for e in schema.validate_document(document(record(median="x"))))
    assert any("better" in e for e in schema.validate_document(document(record(better="faster"))))
    assert any("n" in e for e in schema.validate_document(document(record(n=0))))
    missing = record()
    del missing["p95"]
    assert any("p95" in e for e in schema.validate_document(document(missing)))


def test_statistics_must_be_ordered():
    assert any("order" in e for e in schema.validate_document(document(record(min=5.0, median=2.0))))
    assert any("order" in e for e in schema.validate_document(document(record(p95=1.0))))


def test_duplicate_workload_engine_pairs_are_reported():
    errors = schema.validate_document(document(record(), record()))
    assert any("duplicate" in e for e in errors)


def test_empty_results_are_reported():
    doc = document()
    doc["results"] = []
    assert any("results" in e for e in schema.validate_document(doc))


def test_validation_does_not_modify_the_document():
    doc = document()
    before = copy.deepcopy(doc)
    schema.validate_document(doc)
    assert doc == before
