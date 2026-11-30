"""Static checks on the exported NiFi flow definition (nifi/flows/ingest-to-raw.json)."""
import json

import pytest

EXPECTED_TABLES = {"categorias", "vendedores", "compradores", "productos", "pedidos", "detalle_pedido", "pagos"}
SENSITIVE_PARAMETERS = {"postgres.password", "mongo.password", "minio.access.key", "minio.secret.key"}
DEV_SECRETS = ["minioadmin", "marketplace_dev", "mongo_dev", "postgres_dev"]


@pytest.fixture(scope="module")
def snapshot(flow_file):
    return json.loads(flow_file.read_text(encoding="utf-8"))


def walk_groups(group):
    yield group
    for child in group.get("processGroups", []):
        yield from walk_groups(child)


def processors(group):
    return [p for g in walk_groups(group) for p in g.get("processors", [])]


def short_type(processor):
    return processor["type"].rsplit(".", 1)[-1]


def child(snapshot, name):
    return next(g for g in snapshot["flowContents"]["processGroups"] if g["name"] == name)


def test_flow_file_is_committed(flow_file):
    assert flow_file.is_file(), f"missing exported flow: {flow_file}"


def test_root_group_has_one_child_group_per_source(snapshot):
    root = snapshot["flowContents"]
    assert root["name"] == "ingest-to-raw"
    assert {g["name"] for g in root["processGroups"]} == {"postgres", "mongo", "csv", "kafka"}


def test_postgres_extraction_is_incremental_for_every_table(snapshot):
    queries = [p for p in processors(child(snapshot, "postgres")) if short_type(p) == "QueryDatabaseTableRecord"]
    assert {p["properties"]["Table Name"] for p in queries} == EXPECTED_TABLES
    for query in queries:
        assert query["properties"]["Maximum-value Columns"] == "updated_at", query["name"]


def test_every_source_writes_to_the_lake_with_put_s3_object(snapshot):
    for group in snapshot["flowContents"]["processGroups"]:
        puts = [p for p in processors(group) if short_type(p) == "PutS3Object"]
        assert puts, f"group {group['name']} has no PutS3Object"
        for put in puts:
            assert put["properties"]["Bucket"] == "#{minio.bucket}"
            assert put["properties"]["Object Key"].startswith("raw/")
            assert "fecha=" in put["properties"]["Object Key"]


def test_kafka_group_consumes_clickstream_and_merges_micro_batches(snapshot):
    kafka = child(snapshot, "kafka")
    types = {short_type(p) for p in processors(kafka)}
    assert {"ConsumeKafkaRecord_2_6", "MergeRecord", "PutS3Object"} <= types
    consumer = next(p for p in processors(kafka) if short_type(p) == "ConsumeKafkaRecord_2_6")
    assert consumer["properties"]["topic"] == "#{kafka.topic}"
    assert consumer["properties"]["auto.offset.reset"] == "earliest"
    merge = next(p for p in processors(kafka) if short_type(p) == "MergeRecord")
    assert merge["properties"]["max-bin-age"] == "60 sec"


def test_csv_group_lists_and_fetches_files(snapshot):
    types = {short_type(p) for p in processors(child(snapshot, "csv"))}
    assert {"ListFile", "FetchFile"} <= types


def test_connection_settings_come_from_parameters(snapshot):
    text = json.dumps(snapshot["flowContents"])
    for reference in ["#{postgres.url}", "#{minio.endpoint}", "#{kafka.bootstrap}"]:
        assert reference in text


def test_sensitive_parameters_are_declared_and_have_no_value(snapshot):
    contexts = list(snapshot["parameterContexts"].values())
    assert len(contexts) == 1
    parameters = {p["name"]: p for p in contexts[0]["parameters"]}
    for name in SENSITIVE_PARAMETERS:
        assert parameters[name]["sensitive"] is True, name
        assert parameters[name].get("value") in (None, ""), name


def test_no_development_secret_is_stored_in_the_export(flow_file):
    text = flow_file.read_text(encoding="utf-8")
    for secret in DEV_SECRETS:
        assert secret not in text, secret
