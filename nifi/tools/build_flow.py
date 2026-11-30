"""Builds the `ingest-to-raw` flow through the NiFi REST API and exports its definition.

The exported JSON (`nifi/flows/ingest-to-raw.json`) is what `nifi_init.py` uploads on
`docker compose up`. This script is the reproducible source of that file: change the
flow here (or in the UI) and export again, see the README section "Ingestion (NiFi -> raw)".

    docker compose run --rm --entrypoint python nifi-init build_flow.py --replace

Sensitive parameters get a throw-away placeholder while building; NiFi never exports
sensitive values, so the committed JSON holds no secret.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from nifi_init import GROUP_NAME, NifiApi

CONTEXT_NAME = "ingest-to-raw-params"
TABLES = ["categorias", "vendedores", "compradores", "productos", "pedidos", "detalle_pedido", "pagos"]
MONGO_COLLECTIONS = ["catalogo", "resenas"]
PLACEHOLDER = "placeholder-never-exported"

# name, default value, sensitive, description
PARAMETERS = [
    ("postgres.url", "jdbc:postgresql://postgres:5432/marketplace", False, "JDBC URL of the OLTP source"),
    ("postgres.user", "marketplace", False, "PostgreSQL user (value set by nifi-init from the environment)"),
    ("postgres.password", PLACEHOLDER, True, "PostgreSQL password"),
    ("mongo.uri", "mongodb://mongo:27017/?authSource=admin", False, "MongoDB connection URI without credentials"),
    ("mongo.user", "mongo", False, "MongoDB user"),
    ("mongo.password", PLACEHOLDER, True, "MongoDB password"),
    ("minio.endpoint", "http://minio:9000", False, "S3 endpoint of the data lake (MinIO)"),
    ("minio.bucket", "datalake", False, "Lake bucket"),
    ("minio.access.key", PLACEHOLDER, True, "MinIO access key"),
    ("minio.secret.key", PLACEHOLDER, True, "MinIO secret key"),
    ("kafka.bootstrap", "kafka:9092", False, "Kafka bootstrap servers"),
    ("kafka.topic", "clickstream", False, "Clickstream topic"),
]

# Every record in raw is JSON Lines; the path is raw/<source>/<entity>/fecha=<ingestion date>/.
LAKE_ATTRIBUTES = {
    "lake.fecha": "${now():format('yyyy-MM-dd', 'UTC')}",
    "lake.stamp": "${now():format(\"yyyyMMdd'T'HHmmssSSS\", 'UTC')}_${uuid:substringBefore('-')}",
}
OBJECT_KEY = "raw/${lake.source}/${lake.entity}/fecha=${lake.fecha}/${lake.entity}_${lake.stamp}.json"


class Builder:
    def __init__(self, api: NifiApi):
        self.api = api
        self.processor_types = {
            t["type"].rsplit(".", 1)[-1]: t for t in api.call("GET", "/flow/processor-types")["processorTypes"]
        }
        self.service_types = {
            t["type"].rsplit(".", 1)[-1]: t
            for t in api.call("GET", "/flow/controller-service-types")["controllerServiceTypes"]
        }
        self.processors: list[str] = []
        self.services: list[str] = []
        self.context_id: str | None = None

    # -- primitives --
    def group(self, name: str, parent: str, x: int, y: int) -> str:
        component = {"name": name, "position": {"x": x, "y": y}}
        if self.context_id:
            component["parameterContext"] = {"id": self.context_id}
        body = {"revision": {"version": 0}, "component": component}
        return self.api.call("POST", f"/process-groups/{parent}/process-groups", json=body)["id"]

    def service(self, group: str, short_type: str, name: str, properties: dict) -> str:
        spec = self.service_types[short_type]
        body = {
            "revision": {"version": 0},
            "component": {"type": spec["type"], "bundle": spec["bundle"], "name": name, "properties": properties},
        }
        service_id = self.api.call("POST", f"/process-groups/{group}/controller-services", json=body)["id"]
        self.services.append(service_id)
        return service_id

    def processor(self, group, short_type, name, properties, x, y, period="0 sec", terminate=()) -> str:
        spec = self.processor_types[short_type]
        config = {
            "properties": properties,
            "schedulingPeriod": period,
            "autoTerminatedRelationships": list(terminate),
        }
        body = {
            "revision": {"version": 0},
            "component": {
                "type": spec["type"],
                "bundle": spec["bundle"],
                "name": name,
                "position": {"x": x, "y": y},
                "config": config,
            },
        }
        processor_id = self.api.call("POST", f"/process-groups/{group}/processors", json=body)["id"]
        self.processors.append(processor_id)
        return processor_id

    def connect(self, group: str, source: str, destination: str, relationships: list[str]) -> None:
        def end(component_id):
            return {"id": component_id, "groupId": group, "type": "PROCESSOR"}

        body = {
            "revision": {"version": 0},
            "component": {
                "source": end(source),
                "destination": end(destination),
                "selectedRelationships": relationships,
            },
        }
        self.api.call("POST", f"/process-groups/{group}/connections", json=body)

    # -- shared pieces --
    def lake_update(self, group: str, source: str, entity: str, x: int, y: int, name: str = "set lake path") -> str:
        properties = {"lake.source": source, "lake.entity": entity, **LAKE_ATTRIBUTES}
        return self.processor(group, "UpdateAttribute", name, properties, x, y)

    def put_s3(self, group: str, credentials: str, x: int, y: int) -> str:
        properties = {
            "Bucket": "#{minio.bucket}",
            "Object Key": OBJECT_KEY,
            "Region": "us-east-1",
            "Endpoint Override URL": "#{minio.endpoint}",
            "use-path-style-access": "true",
            "Content Type": "application/x-ndjson",
            "AWS Credentials Provider service": credentials,
        }
        put = self.processor(group, "PutS3Object", "write to raw (MinIO)", properties, x, y, terminate=["success"])
        self.connect(group, put, put, ["failure"])  # retry on failure, never drop data
        return put

    # -- the flow --
    def create_context(self) -> None:
        parameters = [
            {"parameter": {"name": n, "value": v, "sensitive": s, "description": d}} for n, v, s, d in PARAMETERS
        ]
        body = {
            "revision": {"version": 0},
            "component": {
                "name": CONTEXT_NAME,
                "description": "Connection settings of the ingestion flows; secrets are set by nifi-init",
                "parameters": parameters,
            },
        }
        self.context_id = self.api.call("POST", "/parameter-contexts", json=body)["id"]

    def build(self) -> str:
        self.create_context()
        root = self.api.root_id()
        top = self.group(GROUP_NAME, root, 100, 100)

        credentials = self.service(
            top,
            "AWSCredentialsProviderControllerService",
            "minio credentials",
            {"Access Key": "#{minio.access.key}", "Secret Key": "#{minio.secret.key}"},
        )
        pool = self.service(
            top,
            "DBCPConnectionPool",
            "postgres marketplace",
            {
                "Database Connection URL": "#{postgres.url}",
                "Database Driver Class Name": "org.postgresql.Driver",
                "database-driver-locations": "/opt/nifi/drivers/postgresql.jar",
                "Database User": "#{postgres.user}",
                "Password": "#{postgres.password}",
            },
        )
        mongo = self.service(
            top,
            "MongoDBControllerService",
            "mongo marketplace",
            {"mongo-uri": "#{mongo.uri}", "Database User": "#{mongo.user}", "Password": "#{mongo.password}"},
        )
        writer_formats = {
            "output-grouping": "output-oneline",
            "Pretty Print JSON": "false",
            "Date Format": "yyyy-MM-dd",
            "Timestamp Format": "yyyy-MM-dd'T'HH:mm:ss.SSS",
            "Schema Write Strategy": "no-schema",
        }
        writer = self.service(top, "JsonRecordSetWriter", "json lines writer", writer_formats)
        json_reader = self.service(top, "JsonTreeReader", "json reader", {})
        csv_reader = self.service(
            top, "CSVReader", "csv reader (header row)", {"Skip Header Line": "true", "CSV Format": "rfc-4180"}
        )

        self.build_postgres(top, pool, writer, credentials)
        self.build_mongo(top, mongo, json_reader, writer, credentials)
        self.build_csv(top, csv_reader, writer, credentials)
        self.build_kafka(top, json_reader, writer, credentials)
        return top

    def build_postgres(self, top, pool, writer, credentials):
        group = self.group("postgres", top, 100, 100)
        lake = self.lake_update(group, "postgres", "${tablename}", 700, 300)
        put = self.put_s3(group, credentials, 700, 550)
        self.connect(group, lake, put, ["success"])
        for index, table in enumerate(TABLES):
            query = self.processor(
                group,
                "QueryDatabaseTableRecord",
                f"extract {table}",
                {
                    "Database Connection Pooling Service": pool,
                    "db-fetch-db-type": "PostgreSQL",
                    "Table Name": table,
                    "Maximum-value Columns": "updated_at",
                    "qdbtr-record-writer": writer,
                    "dbf-user-logical-types": "true",
                },
                x=50 + index * 220,
                y=50,
                period="30 sec",
            )
            self.connect(group, query, lake, ["success"])

    def build_mongo(self, top, mongo, json_reader, writer, credentials):
        group = self.group("mongo", top, 400, 100)
        put = self.put_s3(group, credentials, 300, 650)
        for index, collection in enumerate(MONGO_COLLECTIONS):
            x = 50 + index * 400
            get = self.processor(
                group,
                "GetMongo",
                f"extract {collection}",
                {
                    "mongo-client-service": mongo,
                    "Mongo Database Name": "marketplace",
                    "Mongo Collection Name": collection,
                    "json-type": "Standard",
                    "use-pretty-printing": "false",
                    "results-per-flowfile": "100000",  # whole collection as one JSON array
                },
                x=x,
                y=50,
                period="24 hours",
                terminate=["failure", "original"],
            )
            # GetMongo emits a JSON array; raw keeps JSON Lines like every other source.
            convert = self.processor(
                group,
                "ConvertRecord",
                f"{collection} to json lines",
                {"record-reader": json_reader, "record-writer": writer},
                x,
                250,
                terminate=["failure"],
            )
            lake = self.lake_update(group, "mongo", collection, x, 450, f"set lake path {collection}")
            self.connect(group, get, convert, ["success"])
            self.connect(group, convert, lake, ["success"])
            self.connect(group, lake, put, ["success"])

    def build_csv(self, top, csv_reader, writer, credentials):
        group = self.group("csv", top, 700, 100)
        listing = self.processor(
            group,
            "ListFile",
            "list csv files",
            {"Input Directory": "/data/csv", "File Filter": ".*\\.csv", "listing-strategy": "timestamps"},
            50,
            50,
            period="60 sec",
        )
        fetch = self.processor(
            group, "FetchFile", "fetch csv file", {}, 50, 200, terminate=["failure", "not.found", "permission.denied"]
        )
        convert = self.processor(
            group,
            "ConvertRecord",
            "csv to json lines",
            {"record-reader": csv_reader, "record-writer": writer},
            50,
            350,
            terminate=["failure"],
        )
        lake = self.lake_update(group, "csv", "${filename:substringBeforeLast('.')}", 50, 500)
        put = self.put_s3(group, credentials, 50, 650)
        self.connect(group, listing, fetch, ["success"])
        self.connect(group, fetch, convert, ["success"])
        self.connect(group, convert, lake, ["success"])
        self.connect(group, lake, put, ["success"])

    def build_kafka(self, top, json_reader, writer, credentials):
        group = self.group("kafka", top, 1000, 100)
        consume = self.processor(
            group,
            "ConsumeKafkaRecord_2_6",
            "consume clickstream",
            {
                "bootstrap.servers": "#{kafka.bootstrap}",
                "topic": "#{kafka.topic}",
                "group.id": "nifi-raw",
                "auto.offset.reset": "earliest",
                "record-reader": json_reader,
                "record-writer": writer,
            },
            50,
            50,
            period="0 sec",  # continuous: NiFi polls Kafka and waits inside the consumer
            terminate=["parse.failure"],
        )
        merge = self.processor(
            group,
            "MergeRecord",
            "micro-batch (500+ events or 60 s)",
            {
                "record-reader": json_reader,
                "record-writer": writer,
                "min-records": "500",
                "max-records": "20000",
                "max-bin-age": "60 sec",
            },
            50,
            250,
            period="5 sec",
            terminate=["failure", "original"],
        )
        lake = self.lake_update(group, "kafka", "clickstream", 50, 450)
        put = self.put_s3(group, credentials, 50, 650)
        self.connect(group, consume, merge, ["success"])
        self.connect(group, merge, lake, ["merged"])
        self.connect(group, lake, put, ["success"])

    # -- checks / cleanup --
    def set_services_state(self, group_id: str, state: str) -> None:
        self.api.call(
            "PUT",
            f"/flow/process-groups/{group_id}/controller-services",
            json={"id": group_id, "state": state, "disconnectedNodeAcknowledged": False},
        )
        wanted = "ENABLED" if state == "ENABLED" else "DISABLED"

        def states():
            url = f"/flow/process-groups/{group_id}/controller-services?includeAncestorGroups=false&includeDescendantGroups=true"
            return self.api.call("GET", url)["controllerServices"]

        self.api.poll(states, lambda items: all(s["component"]["state"] == wanted for s in items), f"services {wanted}")

    def invalid_components(self) -> list[str]:
        problems = []
        for processor_id in self.processors:
            component = self.api.call("GET", f"/processors/{processor_id}")["component"]
            if component["validationStatus"] != "VALID":
                problems.append(f"{component['name']}: {component.get('validationErrors')}")
        return problems


def reset(api: NifiApi) -> None:
    """Removes a previously deployed copy (group and parameter context) so the build starts clean."""
    group_id = api.find_process_group(GROUP_NAME)
    if group_id:
        api.call("PUT", f"/flow/process-groups/{group_id}", json={"id": group_id, "state": "STOPPED"})
        api.poll(
            lambda: api.call("GET", f"/flow/process-groups/{group_id}/status")["processGroupStatus"]["aggregateSnapshot"],
            lambda s: s["activeThreadCount"] == 0,
            "processors to stop",
        )
        api.call(
            "PUT",
            f"/flow/process-groups/{group_id}/controller-services",
            json={"id": group_id, "state": "DISABLED", "disconnectedNodeAcknowledged": False},
        )
        url = f"/flow/process-groups/{group_id}/controller-services?includeAncestorGroups=false&includeDescendantGroups=true"
        api.poll(
            lambda: api.call("GET", url)["controllerServices"],
            lambda items: all(s["component"]["state"] == "DISABLED" for s in items),
            "services to disable",
        )
        # Connections must be empty to delete the group: drop their queued flowfiles first.
        flow = api.call("GET", f"/flow/process-groups/{group_id}")
        drop_queues(api, flow["processGroupFlow"])
        version = api.call("GET", f"/process-groups/{group_id}")["revision"]["version"]
        api.call("DELETE", f"/process-groups/{group_id}?version={version}")
    for context in api.call("GET", "/flow/parameter-contexts")["parameterContexts"]:
        if context["component"]["name"] == CONTEXT_NAME:
            version = context["revision"]["version"]
            api.call("DELETE", f"/parameter-contexts/{context['id']}?version={version}")


def drop_queues(api: NifiApi, process_group_flow: dict) -> None:
    for connection in process_group_flow["flow"]["connections"]:
        request = api.call("POST", f"/flowfile-queues/{connection['id']}/drop-requests")["dropRequest"]
        api.poll(
            lambda r=request: api.call("GET", f"/flowfile-queues/{connection['id']}/drop-requests/{r['id']}")["dropRequest"],
            lambda r: r["finished"],
            "queue drop",
        )
    for child in process_group_flow["flow"]["processGroups"]:
        drop_queues(api, api.call("GET", f"/flow/process-groups/{child['id']}")["processGroupFlow"])


def export(api: NifiApi, group_id: str, destination: str) -> None:
    response = api.session.request("GET", f"{api.base}/process-groups/{group_id}/download", timeout=60)
    response.raise_for_status()
    snapshot = response.json()
    with open(destination, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(snapshot, handle, indent=2, sort_keys=True)
        handle.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--replace", action="store_true", help="delete a deployed copy first (group + parameter context)")
    parser.add_argument("--output", default=os.environ.get("FLOW_FILE", "/flows/ingest-to-raw.json"))
    parser.add_argument("--keep", action="store_true", help="leave the built group in NiFi after exporting")
    args = parser.parse_args()

    api = NifiApi(os.environ.get("NIFI_URL", "http://nifi:8080"))
    if api.find_process_group(GROUP_NAME):
        if not args.replace:
            print(f"'{GROUP_NAME}' already exists in NiFi; use --replace to rebuild it", file=sys.stderr)
            return 1
    if args.replace:
        reset(api)

    builder = Builder(api)
    group_id = builder.build()
    builder.set_services_state(group_id, "ENABLED")
    problems = builder.invalid_components()
    builder.set_services_state(group_id, "DISABLED")
    if problems:
        print("invalid components:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    export(api, group_id, args.output)
    print(f"exported {args.output}")
    if not args.keep:
        reset(api)
    return 0


if __name__ == "__main__":
    sys.exit(main())
