# Design decisions and deviations

Running log of choices that differ from the course defaults or from the obvious setup.
Each entry feeds the "Design decisions" and "Limitations" sections of the technical report.
Dates use the dd/mm/yyyy format in this document.

| ID | Date | Topic |
|---|---|---|
| D-01 | 30/11/2026 | Environment template named `env.example` |
| D-02 | 30/11/2026 | MinIO image from Bitnami legacy |
| D-03 | 30/11/2026 | Metabase published on host port 3030 |
| D-04 | 30/11/2026 | Docker Desktop must be running before `docker compose` |
| D-05 | 30/11/2026 | NiFi 1.x over plain HTTP |
| D-06 | 30/11/2026 | One PostgreSQL instance with four databases |
| D-07 | 30/11/2026 | Date format: dd/mm/yyyy for people, ISO 8601 for storage and lake paths |
| D-08 | 30/11/2026 | Raw path convention and ingestion-date partition |
| D-09 | 30/11/2026 | Raw format: JSON Lines for every source (CSV converted) |
| D-10 | 30/11/2026 | Incremental PostgreSQL extraction by `updated_at` every 30 s |
| D-11 | 30/11/2026 | MongoDB: full daily snapshot instead of incremental extraction |
| D-12 | 30/11/2026 | Kafka micro-batches (500 events or 60 s) |
| D-13 | 30/11/2026 | Flows deployed automatically by `nifi-init`, secrets kept out of the export |
| D-14 | 30/11/2026 | NiFi processor choices and workarounds |
| D-15 | 30/11/2026 | Quality stage rebuilds each entity from all raw objects |
| D-16 | 30/11/2026 | Curated partitioning by business date |
| D-17 | 30/11/2026 | Rejected zone format and rule precedence |
| D-18 | 30/11/2026 | Children of a rejected order are rejected too |
| D-19 | 30/11/2026 | Quality code runs in its own image and in Airflow |

## D-01 Environment template named `env.example`
- **Decision:** the credentials template is `env.example` instead of the usual `.env.example`.
- **Why:** a non-hidden file name is visible in every file explorer, including on Windows; `.env` itself stays git-ignored.
- **Impact:** none at runtime. `docker-compose.yml` falls back to the same defaults, so `.env` is optional.
- **Reversible:** `git mv env.example .env.example` and update the README.

## D-02 MinIO image from Bitnami legacy
- **Decision:** `bitnamilegacy/minio:2025.4.22-debian-12-r2` for both `minio` and `minio-init` (it bundles the `mc` client).
- **Why:** upstream `minio/minio` and `minio/mc` images are no longer published on Docker Hub, and the quay.io mirror returned HTTP 401. The 2025.4.22 build is the last one with the full web console on port 9001.
- **Impact:** same S3 API and console. The image is frozen, so it receives no further updates.
- **Limitation for the report:** dependency on a legacy, unmaintained image.

## D-03 Metabase published on host port 3030
- **Decision:** Metabase listens on 3000 inside its container but is published on host port **3030**.
- **Why:** host port 3000 was already in use by another local process (a Node.js server) on the development machine, and it is a common default for dev servers.
- **How to change:** set `METABASE_PORT` in `.env`.
- The full host port map is in the README ("Host port map"). Other non-default ports: Airflow on 8081 (NiFi owns 8080) and the Kafka external listener on 9094.

## D-04 Docker Desktop must be running before `docker compose`
- **Decision:** documented as a prerequisite rather than automated.
- **Why:** on Windows the Docker engine only exists while Docker Desktop is running. It was found closed during the first setup and had to be started manually.
- **Check:** `docker info` must succeed before `docker compose up -d --build`.

## D-05 NiFi 1.x over plain HTTP
- **Decision:** `apache/nifi:1.28.1` on `http://localhost:8080/nifi` without login.
- **Why:** NiFi 2.x forces HTTPS with generated single-user credentials, which adds certificate and login friction to a local demo and to a from-scratch start. 1.28.1 is the latest 1.x release and supports exporting flow definitions.
- **Limitation for the report:** no authentication on the NiFi UI. Acceptable only for a local, non-exposed environment.

## D-06 One PostgreSQL instance with four databases
- **Decision:** one `postgres:16` container hosts `marketplace` (OLTP source), `dw`, `airflow` and `metabase`, each with its own owner user.
- **Why:** it lowers RAM use (the full stack runs in about 4.5 GB) and keeps the compose file simple.
- **Trade-off:** source and warehouse share a server, so a heavy DW load can affect the source. In production they would be separate servers.

## D-07 Date format
- **People-facing dates** (report, decision sheet, dashboard labels, this log) use **dd/mm/yyyy**.
- **Stored dates and lake paths** use ISO 8601: `YYYY-MM-DD` and the partition key `fecha=YYYY-MM-DD`, for example `raw/postgres/pedidos/fecha=2026-11-30/`.
- **Why the split:** `dd/mm/yyyy` contains `/`, which object storage treats as a folder separator. Used in a path it would nest folders as day → month → year: days from different months would mix and the folders would not sort chronologically. It would also break Hive-style partition pruning in Parquet readers. ISO sorts correctly as text and is what pandas, pyarrow and PostgreSQL parse without ambiguity.

## D-08 Raw path convention and ingestion-date partition
- **Decision:** `s3://datalake/raw/<source>/<entity>/fecha=YYYY-MM-DD/<entity>_<yyyyMMdd'T'HHmmssSSS>_<uuid8>.json`, with `<source>` in `postgres | mongo | csv | kafka` and `<entity>` the table, collection, file name (without extension) or topic.
- **`fecha` is the ingestion date** (UTC day on which NiFi wrote the object), not the business date of the records. Partitioning by business date (`fecha_pedido`, event `ts`) happens in the curated zone (T4), where the quality stage reads raw and writes Parquet.
- **Why:** NiFi writes while it extracts, without inspecting record contents; an ingestion-date partition is what the course convention ("fuente y fecha") needs and makes reprocessing one day of ingestion trivial. A record that changes later appears again in a newer partition, and the curated stage keeps the latest version.
- **Impact:** the same business day can be spread over several raw partitions; consumers must deduplicate (T4, idempotent by key). Paths use ISO dates, see D-07.

## D-09 Raw format: JSON Lines for every source
- **Decision:** every object in raw is JSON Lines (`.json`, one record per line, `Content-Type: application/x-ndjson`), including the CSV sources, which NiFi converts with a `CSVReader` (header row, inferred types).
- **Why:** one format to read in the quality stage and in tests; PostgreSQL rows, Mongo documents and Kafka events already are JSON-like, and converting the two small CSV files costs one `ConvertRecord`. Types are inferred (`pedido_id` becomes a number) rather than kept as text.
- **Trade-off:** raw is no longer a byte-for-byte copy of the CSV. Acceptable here because the files are regenerated from a fixed seed; a production lake would also keep the original file.
- PostgreSQL timestamps are written as `yyyy-MM-dd'T'HH:mm:ss.SSS` (UTC) and dates as `yyyy-MM-dd`; `NUMERIC` columns are JSON numbers.

## D-10 Incremental PostgreSQL extraction by `updated_at` every 30 s
- **Decision:** one `QueryDatabaseTableRecord` per table (all 7) with Maximum-value Column `updated_at`. NiFi stores the largest value seen as processor state and the next run only selects `updated_at > <state>`. Schedule: every 30 s (a demo value; hourly or nightly in production).
- **First run** extracts the whole table (initial load strategy "Start at Beginning"); later runs write nothing when no row changed (verified by the lake tests).
- **Limitations (for the report):** (1) hard deletes are invisible to this method; (2) a row changed with exactly the same `updated_at` as the stored maximum after it was read would be missed (the generators and tests always move `updated_at` forward); (3) the state lives in the `nifi_state` volume, so `docker compose down -v` forgets it and the next start re-extracts everything.

## D-11 MongoDB: full daily snapshot
- **Decision:** `catalogo` and `resenas` are extracted completely every 24 h (and once when the flow starts). Incremental extraction is only required for the relational source.
- **Impact:** each run writes a full snapshot under that day's `fecha=` partition. Several runs on the same day (for example after a NiFi restart that clears state) add more snapshots to the same partition; T4 must take the latest snapshot per `_id`.
- **Limitation:** raw grows by one full copy of both collections per day. Acceptable for 3,500 small documents; a real deployment would filter on `actualizado_en`.

## D-12 Kafka micro-batches (500 events or 60 s)
- **Decision:** `ConsumeKafkaRecord_2_6` reads `clickstream` with consumer group `nifi-raw` and offset reset `earliest`, then `MergeRecord` builds micro-batches that close at 500 or more events (maximum 20,000) or after 60 s, whichever comes first. One object per micro-batch is written.
- **Why:** one object per event would flood the lake with tiny files; a bounded wait keeps raw at most about a minute behind the stream. The 90-day backfill (about 115,000 events) lands as a handful of large objects; live events (2 per second by default) as one object per minute.
- **Delivery semantics:** at-least-once. Offsets are committed by NiFi after the batch is handed to the next queue, so a restart can duplicate events that were still being merged. The 50 duplicate events injected by the generators are not removed here (quality stage, T4).
- Unparseable messages go to `parse.failure`, which is auto-terminated (they are not written to raw). Revisit if poison messages need to be kept.

## D-13 Flows deployed automatically by `nifi-init`, secrets kept out of the export
- **Decision:** the flow is committed as `nifi/flows/ingest-to-raw.json` (NiFi "download flow definition" format). A one-shot `nifi-init` service waits for NiFi, uploads the definition through the REST API if the process group `ingest-to-raw` does not exist, fills the parameter context from environment variables, enables the controller services and starts the processors.
- **Why:** the project must come up from scratch with `docker compose up`; clicking in the UI is not reproducible. The exported JSON is also the deliverable "flujos de NiFi exportados".
- **Secrets:** connection settings live in the parameter context `ingest-to-raw-params`. Passwords and the MinIO keys are sensitive parameters, which NiFi exports without a value; `nifi-init` sets them from the same variables as the rest of the compose file (`env.example`). A test fails if a development secret appears in the JSON.
- **Idempotent:** a second run finds the group and does not upload again; it only fills parameters that have no value (repairs a half-finished deployment) and makes sure services are enabled and processors are running. `nifi-init` also waits for `generators` and `kafka-init`, so the once-a-day Mongo extraction never runs against empty collections.
- **Reproducible export:** `nifi/tools/build_flow.py` builds the same flow through the REST API and exports it (see README). Editing the flow in the UI and downloading it again is equally valid.
- No new host port is published.

## D-14 NiFi processor choices and workarounds
- **`GetMongoRecord` does not work here:** it fails with `SchemaNotFoundException: Cannot inherit Schema from Record` because it needs a schema registry. The flow uses `GetMongo` (Standard JSON, whole collection as one array) followed by `ConvertRecord` with schema inference, which also yields JSON Lines.
- **MinIO as S3:** `PutS3Object` with endpoint override `#{minio.endpoint}`, path-style access, region `us-east-1` and an `AWSCredentialsProviderControllerService`. On failure the processor retries itself (the flow file is kept, never dropped).
- **JDBC:** the PostgreSQL driver is the jar baked into the NiFi image (`/opt/nifi/drivers/postgresql.jar`).
- **CSV:** `ListFile` with timestamp tracking ingests each file version once; a regenerated file (new modification time) is ingested again as a new object. `./data/csv` is mounted read-only.
- **Empty runs:** the lake tests check that an unchanged PostgreSQL table writes no new object.
- **Run schedules** (PostgreSQL 30 s, CSV listing 60 s, Kafka consumer continuous, Mongo 24 h) are demo values and plain processor settings in the exported JSON.

## D-15 Quality stage rebuilds each entity from all raw objects
- **Decision:** `python -m quality.run` reads **every** raw object of an entity, consolidates versions, applies the rules and replaces `curated/<entity>/` and `rejected/<entity>/`. There is no state about which raw objects were already processed.
- **Why:** raw holds several versions of the same row (incremental PostgreSQL, daily MongoDB snapshots) and redelivered Kafka events (D-08, D-11, D-12). Rebuilding from the full history makes the result a pure function of raw: running twice gives byte-identical Parquet objects (checked by comparing ETags), and a re-ingested or late row needs no special case.
- **How replacement works:** new objects are written first and only then the objects left from earlier runs are deleted, so readers never see an empty prefix.
- **Limitation for the report:** cost grows with the size of raw (about 8 s for 116,000 events and 40 raw objects here). A production version would process only new raw partitions and merge them into curated.
- **Versions:** relational entities keep the latest `updated_at` per key (R08); `catalogo` the latest `actualizado_en`; entities without a version column (`resenas`, CSV files) keep the row from the latest raw object.

## D-16 Curated partitioning by business date
- **Decision:** `curated/<entity>/fecha=YYYY-MM-DD/part-0000.parquet` with the **business** date: `fecha_pedido` for orders, `ts` for clickstream, `fecha_despacho` for shipments, `fecha` for reviews; `detalle_pedido` and `pagos` take the date of their order. One file per day and entity.
- **Reference data is not partitioned:** `categorias`, `vendedores`, `compradores`, `productos`, `catalogo` and `mensajerias` are small and have no event date, so each is one file (`curated/<entity>/part-0000.parquet`).
- **Why a different date than raw:** raw partitions are ingestion dates (D-08); queries and the DW load care about when the event happened.
- **Types:** timestamps are naive UTC, amounts are doubles, nullable integers are `Int64`; the MongoDB `atributos` document is stored as JSON text because its keys vary by category.

## D-17 Rejected zone format and rule precedence
- **Decision:** `rejected/<entity>/fecha=<run date>/part-0000.parquet` holds the rejected rows with their columns as they were when the rule fired, plus `rule_id`, `motivo` (Spanish text) and `raw_object` (raw file of origin). The prefix is replaced on every run, so it shows the rejects of the latest run; the history of counts is in `reports/quality/fecha=<run date>/quality_report.json`.
- **Rule precedence:** rules run in id order and a row is rejected once, by the first reject rule that fires (a review with score 0 and an unknown product is an R03 reject, not also R07). Corrections made earlier are visible in the rejected row.
- **Why Parquet:** same format and tooling as curated; a `motivo` per row is what the course asks for.

## D-18 Children of a rejected order are rejected too
- **Decision:** `detalle_pedido`, `pagos` and `envios` whose `pedido_id` is not among the accepted orders are rejected with R09 (motivo "El pedido asociado fue rechazado o no existe").
- **Why not keep them:** an orphan row would fail the foreign key of the data warehouse load or silently fall out of every join. Rejecting it here keeps curated referentially consistent and makes the loss visible in the report.
- **Consequence:** with the default seed, the 5 orders with `monto <= 0` also remove 7 order lines, 5 payments and 5 shipments. Reviews of unknown products are handled the same way (R07).

## D-19 Quality code runs in its own image and in Airflow
- **Decision:** `quality/` is a Python package (pandas, pyarrow, boto3) with its own small image (`ecommerce-quality`, Python 3.12, same library versions as the Airflow image). Services `quality` (runs the stage) and `quality-tests` (pytest) are in the `quality` compose profile, so `up` does not start them. `./quality` is mounted into both and into Airflow (`/opt/airflow/quality`), so the DAG can call `quality.run.run()` and a rule can be edited without rebuilding.
- **Why a separate image:** the Airflow image does not include pytest and is slow to start; tests and manual runs should not need the scheduler. Library versions match what Airflow 2.10.5 ships, so behaviour is the same in both places (checked with `docker compose exec airflow python -m quality.run --help`).
- **Tests:** unit tests use an in-memory S3 stand-in; integration tests run against MinIO and wait for raw objects of every source. No new host port is published.
- **Report granularity:** the report of a day is overwritten by the next run of that day; a partial run (`--entity`) only lists the entities it processed.
