"""Schema of `results.json` and its validation (the docs and the matrix read only validated results)."""
from __future__ import annotations

SCHEMA_VERSION = 1
STAT_FIELDS = ("min", "median", "p95", "mean", "max")
BETTER = ("lower", "higher")
SAMPLE_KINDS = ("run", "operation")
META_FIELDS = ("generated_at", "seed", "duration_s", "config", "environment")
ENVIRONMENT_FIELDS = ("host_os", "platform", "python", "docker_cpus", "docker_memory_gb", "versions")
VERSION_FIELDS = ("postgresql", "mongodb", "kafka", "minio")


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_meta(meta) -> list[str]:
    if not isinstance(meta, dict):
        return ["meta must be an object"]
    errors = [f"meta.{field} is missing" for field in META_FIELDS if field not in meta]
    environment = meta.get("environment")
    if isinstance(environment, dict):
        errors += [f"meta.environment.{field} is missing" for field in ENVIRONMENT_FIELDS if field not in environment]
        versions = environment.get("versions")
        if isinstance(versions, dict):
            errors += [f"meta.environment.versions.{name} is missing" for name in VERSION_FIELDS if not versions.get(name)]
    elif "environment" in meta:
        errors.append("meta.environment must be an object")
    return errors


def _validate_record(index: int, record) -> list[str]:
    where = f"results[{index}]"
    if not isinstance(record, dict):
        return [f"{where} must be an object"]
    errors = []
    for field in ("workload", "engine", "unit"):
        if not isinstance(record.get(field), str) or not record.get(field):
            errors.append(f"{where}.{field} must be a non-empty string")
    if record.get("better") not in BETTER:
        errors.append(f"{where}.better must be one of {BETTER}")
    if record.get("sample_kind") not in SAMPLE_KINDS:
        errors.append(f"{where}.sample_kind must be one of {SAMPLE_KINDS}")
    if not isinstance(record.get("n"), int) or isinstance(record.get("n"), bool) or record["n"] < 1:
        errors.append(f"{where}.n must be a positive integer")
    if not isinstance(record.get("warmup"), int) or record["warmup"] < 0:
        errors.append(f"{where}.warmup must be zero or more")
    if not isinstance(record.get("params"), dict):
        errors.append(f"{where}.params must be an object")
    numbers_ok = True
    for field in STAT_FIELDS:
        if field not in record:
            errors.append(f"{where}.{field} is missing")
            numbers_ok = False
        elif not _is_number(record[field]):
            errors.append(f"{where}.{field} must be a number")
            numbers_ok = False
    if numbers_ok and not (record["min"] <= record["median"] <= record["p95"] <= record["max"]):
        errors.append(f"{where}: min <= median <= p95 <= max does not hold (statistics out of order)")
    return errors


def validate_document(doc) -> list[str]:
    """Return a list of problems (empty when the document is valid). Never modifies the document."""
    if not isinstance(doc, dict):
        return ["document must be an object"]
    errors = []
    if doc.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    errors += _validate_meta(doc.get("meta")) if "meta" in doc else ["meta is missing"]
    results = doc.get("results")
    if not isinstance(results, list) or not results:
        errors.append("results must be a non-empty list")
        return errors
    seen = set()
    for index, record in enumerate(results):
        errors += _validate_record(index, record)
        if isinstance(record, dict):
            key = (record.get("workload"), record.get("engine"))
            if key in seen:
                errors.append(f"results[{index}]: duplicate workload/engine pair {key}")
            seen.add(key)
    return errors
