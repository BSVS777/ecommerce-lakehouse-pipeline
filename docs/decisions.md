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
| D-20 | 30/11/2026 | Two fact tables: product activity and dispatches |
| D-21 | 30/11/2026 | No buyer personal data in the warehouse (privacy by design) |
| D-22 | 30/11/2026 | Unknown member (surrogate key -1) instead of dropping or failing |
| D-23 | 30/11/2026 | Dimensions upserted (type 1), facts fully reloaded in one transaction |
| D-24 | 30/11/2026 | Seller of an activity row comes from the product; `pedidos` is not additive across products |
| D-25 | 30/11/2026 | Warehouse code in its own image, run by Airflow too; validation report in the lake |
| D-26 | 30/11/2026 | One daily Airflow DAG that calls the pipeline functions directly |
| D-27 | 30/11/2026 | Cube: views for ROLLUP and CUBE, one materialized view for dispatch |
| D-28 | 30/11/2026 | The cube never exposes `pedidos`: it is called `pedidos_producto` |
| D-29 | 30/11/2026 | Confirmed: order count naming, cube outside `dw.run all`, operational notes |
| D-30 | 30/11/2026 | Least-privilege roles applied by a `security-init` one-shot, idempotent |
| D-31 | 30/11/2026 | NiFi connects with a SELECT-only PostgreSQL role and a read-only MongoDB user |
| D-32 | 30/11/2026 | Masked views for support and keyed HMAC pseudonymization of buyers in curated |
| D-33 | 30/11/2026 | Backup and restore with SHA-256 manifest, verified before restoring, into scratch targets |
| D-34 | 30/11/2026 | Retention periods enforced by a command, dry run by default |
| D-35 | 30/11/2026 | Security image built on `postgres:16`; `up` builds it |
| D-36 | 30/11/2026 | Backups run on demand, not on a schedule (for now) |
| D-37 | 01/12/2026 | Metabase provisioned by a one-shot `metabase-init` through the REST API, idempotent by name |
| D-38 | 01/12/2026 | Metabase connects to `dw` as `bi_lector`; provisioning does not need the warehouse loaded |
| D-39 | 01/12/2026 | Dashboard filters are text variables with dropdowns read from cards, not field filters |
| D-40 | 01/12/2026 | Dashboard export: normalized JSON through the API, versioned definitions as the source |
| D-41 | 01/12/2026 | Dashboard content rules and known limits (thresholds, sample content, first start) |
| D-42 | 02/12/2026 | Benchmark harness in its own image and compose profile, isolated objects removed afterwards |
| D-43 | 02/12/2026 | Fair comparison rules: same logical data, idiomatic model per engine, answers verified, no tuning |
| D-44 | 02/12/2026 | Measurement method: warm-up, repetitions, median and p95, committed results with the environment |
| D-45 | 02/12/2026 | The selection matrix is versioned data; weights, performance scores and labels are enforced by tests |
| D-46 | 02/12/2026 | Known limits of the benchmarks and of the matrix |
| D-47 | 02/12/2026 | Matrix outcome: PostgreSQL JSONB wins the catalog role; MongoDB stays because the case needs a document source |
| D-48 | 02/12/2026 | Technical report in Markdown, PDF built in Docker with pandoc and WeasyPrint, diagrams as hand-written SVG |
| D-49 | 02/12/2026 | Clean-run test as a versioned shell script with tested helpers; summary committed, full log ignored |
| D-50 | 09/12/2026 | `minio-init` retries the first connection; PostgreSQL host port configurable; individual IDs out of the published documents |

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

## D-20 Two fact tables: product activity and dispatches
- **Decision:** `fact_actividad_producto` (grain: day x product x seller x channel) and `fact_despachos` (grain: one dispatched order). They share the dimensions `dim_tiempo`, `dim_vendedor` and `dim_canal`; the first adds `dim_producto`, the second `dim_mensajeria`.
- **Why two:** the funnel and the "viewed but not sold" question live at product grain, but dispatch is an event of the **order**. Storing dispatch hours at product grain would repeat the same hours for every product of a multi-product order and inflate sums and counts (10,979 order lines belong to 7,995 orders here). A fact table must have one grain, so the order-level event gets its own table.
- **Impact:** every dashboard question is one query over one fact table; nothing needs a join between facts. Cross-analysis (for example conversion by seller next to dispatch time) joins both facts through the shared dimensions, never fact to fact.
- **Alternative rejected:** one wide fact at product grain with `horas_despacho_total` and `despachos`. It would have worked only if the dispatch measures were allocated across products, which invents data.
- **Reference:** `docs/dw-model.md`.

## D-21 No buyer personal data in the warehouse (privacy by design)
- **Decision:** `compradores` is not loaded at all and no table of the schema `dw` has `correo`, `direccion` or a buyer key. `dim_vendedor` keeps only `nombre` (a business name) and `provincia`; the seller's `correo` is left out. A test fails if any of those column names appears in the schema.
- **Why:** the three business questions are about products, sellers and channels, not about individual buyers, so personal data adds risk (Ley 8968, data minimisation) and no value. What is never copied cannot leak from the warehouse.
- **Consequence:** there is no "buyers per day" or "repeat buyers" measure. If one is needed later it must use a pseudonymous key (keyed hash of `comprador_id`), which belongs to the security task, not to a raw buyer key.
- **Limitation:** curated still holds `correo` and `direccion` in clear text; masking there is part of the security task.

## D-22 Unknown member (surrogate key -1) instead of dropping or failing
- **Decision:** `dim_producto`, `dim_vendedor`, `dim_canal` and `dim_mensajeria` each have a row with surrogate key `-1` ("Desconocido"). A fact whose natural key is not in the dimension points to it. `dim_tiempo` has no unknown member: it is generated from the dates of the same data, so a missing date is a bug and raises `LookupError`.
- **Why:** dropping the row would lose measures silently (the totals would stop matching curated); failing would block the whole load because of one event, for example a click on a product that was removed. With the unknown member the totals still match and the problem is visible: the validation lists `rows_unknown_producto` and `rows_unknown_mensajeria` as information.
- **Today:** with the default data both counters are 0. A clickstream event type outside `view / add_to_cart / checkout / purchase` is an error, not an unknown member, because it would change the meaning of the measures.

## D-23 Dimensions upserted (type 1), facts fully reloaded in one transaction
- **Dimensions:** `INSERT ... ON CONFLICT (natural key) DO UPDATE ... WHERE <attributes changed>` (slowly changing dimension type 1: the attribute is overwritten, no history). Existing rows keep their surrogate key on every rerun, and unchanged rows are not rewritten. Rows are never deleted, so a product that disappears from curated stays and old facts still resolve.
- **Facts:** `DELETE` + `COPY` of the complete content inside **one transaction**, built in memory first. A rerun gives the same rows (compared by row hash in the tests), a failure leaves the previous content, and readers see the old data until the commit.
- **Why full reload and not incremental:** the curated zone is itself rebuilt on every run (D-15), clickstream events can arrive late, and a late event changes the counts of an old day. Recomputing everything is the simplest way to be correct and idempotent. Cost: a few seconds for 47,000 + 7,400 fact rows.
- **Limitation for the report:** cost grows with the size of curated. A production load would reload only the partitions (days) that changed, with the same delete-and-insert per day. No history of changing attributes (SCD type 2) is kept; the questions asked do not need it.

## D-24 Seller of an activity row comes from the product; `pedidos` is not additive across products
- **Seller:** the seller of a row of `fact_actividad_producto` is the seller of the product (`productos.vendedor_id`), because a click has no order and therefore no seller. Checked on the default data: all 10,979 order lines agree with the seller of their order. `fact_despachos` uses the seller of the order (`pedidos.vendedor_id`).
- **Measure `pedidos`:** number of distinct orders that contain the product that day on that channel. It adds up correctly over time, channel and seller, but **not over products**: an order with two products counts once per product. Use `fact_despachos.despachos` for "number of orders". Units, amount and the funnel counts are fully additive.
- **Averages and rates** are always ratios of sums (`sum(horas_despacho) / sum(despachos)`, `sum(compras_click) / sum(visitas)`), never an average of averages. `entregas` exists so that the delivery time has its own additive denominator.
- **Dates:** funnel counts use the event date, sales the order date, dispatch the dispatch date. All are UTC dates, like the lake.

## D-25 Warehouse code in its own image, run by Airflow too; validation report in the lake
- **Decision:** `dw/` is a Python package (pandas, pyarrow, boto3, psycopg2) with its own image (`ecommerce-dw`, same library versions as the Airflow image). Services `dw` (runs `python -m dw.run all`) and `dw-tests` are in the compose profile `dw`, so `up` does not start them. `./dw` is mounted into them and into Airflow (`/opt/airflow/dw`); `./quality` is mounted read-only because the curated zone is read with `quality.lake`.
- **Connection:** `DW_DSN` (set in the `dw` services); inside Airflow the existing `AIRFLOW_CONN_DW` is used, so `docker compose exec airflow python -m dw.run validate` works without more configuration. Database `dw`, schema `dw`, owner user `dw`.
- **Validation:** `validate` recomputes the expected totals from curated with plain pandas (not with the loader's own functions) and compares them with the tables: row counts per dimension, `monto`, `unidades`, order lines per product, events per type, number of dispatches, delivered shipments and dispatch hours. A difference makes the command exit with status 1. The report is written to `reports/dw/fecha=<run date>/validation.json` and overwritten by the next run of the same day.
- No new host port is published.

## D-26 One daily Airflow DAG that calls the pipeline functions directly
- **Decision:** DAG `marketplace_pipeline` (`airflow/dags/marketplace_pipeline.py`) with five tasks in a single chain: `run_quality` -> `load_dimensions` -> `load_facts` -> `validate_warehouse` -> `refresh_cube`. Each task imports and calls the Python function that can also be run by hand (`quality.run.run`, `dw.load.load_dimensions` / `load_facts`, `dw.validate.validate`, `dw.cube.refresh_cube`); there is no `BashOperator` and no `docker compose run` from inside Airflow (that would need the Docker socket). The imports live inside the tasks, so parsing the DAG does not load pandas.
- **Python path:** `./quality` and `./dw` are mounted at `/opt/airflow/quality` and `/opt/airflow/dw`; the Airflow image sets `PYTHONPATH=/opt/airflow` so the task processes started by the scheduler (not only a shell started with `exec`) can import them. The libraries (pandas, pyarrow, boto3, psycopg2) were already in `airflow/requirements.txt`; `pytest` was added for the DAG tests.
- **Schedule and runs:** `@daily`, `start_date` 2026-11-01, `catchup=False`, `max_active_runs=1`, `dagrun_timeout` 1 h, `retries=2` with a 1 minute delay. No catch-up because every run rebuilds curated and the warehouse from everything that is in raw (D-15, D-23), so a missed day is covered by the next run and a backfill of past dates would repeat the same work. One run at a time because two runs would rewrite the same curated objects and `DELETE` + `COPY` the same fact tables. Retries cover transient causes (PostgreSQL or MinIO still starting, NiFi still ingesting: `run_quality` raises when an entity has no raw data yet).
- **Validation fails the run:** `validate_warehouse` raises `AirflowFailException` listing the failed checks, which marks the task and the run failed and skips the retries (the same data would fail the same way). `refresh_cube` does not run, so the cube never reflects a warehouse that did not validate. Checked by deleting a fact row and running the task: it failed with `fact_despachos.count: expected 7421, got 7420` and four more checks.
- **Unpaused at creation:** `is_paused_upon_creation=False`, so after `docker compose up -d --build` the scheduler creates the run of the last complete day by itself once it has parsed the file (observed: success in 19 s on a stack with data). Manual runs: UI or `airflow dags trigger marketplace_pipeline`.
- **XCom:** only small summaries are returned (rows accepted and rejected per entity, load counts, number of checks), never frames or the full report.
- **Behaviours worth knowing:** (1) the scheduler looks for new DAG files every 5 minutes (`dag_dir_list_interval`); `airflow dags reserialize` makes it immediate. (2) `airflow dags test <dag> <past date>` uses that date as the start of the run, so the 1 h `dagrun_timeout` fails the run after the first task; call it without a date (or trigger the DAG). (3) Raw keeps growing with live Kafka events, so two runs hours apart can differ in the clickstream facts; two runs on the same raw give identical tables and cube (compared by row hash).
- **Alternatives rejected:** one DAG per stage (more wiring, no benefit with a strict chain); an Airflow connection plus `PostgresOperator` for the SQL (adds the provider and hides the Python that has the tests); sensors on the NiFi output (the retries do the job here).

## D-27 Cube: views for ROLLUP and CUBE, one materialized view for dispatch
- **Decision:** `dw/sql/cube.sql` (applied by `python -m dw.run cube` and by the `refresh_cube` task, idempotent) creates:
  - `v_cubo_ventas_rollup`: `ROLLUP (anio, anio_mes, fecha), ROLLUP (categoria)` over `fact_actividad_producto`: sales (`monto`, `unidades`, `pedidos_producto`, `precio_medio_unidad`) by day / month / year, overall and per category (8 grouping sets, 1,056 rows on the default data).
  - `v_cubo_embudo_cube`: `CUBE (canal, categoria)`: the funnel (`visitas`, `agregados_carrito`, `checkouts`, `compras_click`) and the four conversion rates for every combination, a channel alone, a category alone and the total (33 rows).
  - `mv_despachos_mes` (**materialized**): dispatch performance per month x carrier x seller from `fact_despachos` (600 rows) with `despachos`, `entregas`, the hour sums and the two averages.
  - `v_despachos_rollup`: `ROLLUP (anio_mes, mensajeria)` over the materialized view (16 rows): average dispatch and delivery time per month, per carrier and overall.
- **Subtotal rows:** every object has an explicit label (`nivel_tiempo`, `nivel_categoria`, `nivel`) built with `GROUPING()`, so a dashboard filters `nivel = 'total'` instead of testing `IS NULL`. The time hierarchy uses `anio_mes` ('YYYY-MM') as the month, because the month number alone repeats between years.
- **Why a materialized view only for dispatch:** the ROLLUP and CUBE views aggregate 47,000 rows and answer in milliseconds, so a view is always fresh at no cost. The dispatch object scans the 7,400 dispatches and joins four dimensions and is read by many dashboard questions, so it is stored and refreshed once per pipeline run. Between refreshes it is stale on purpose (a test deletes a fact row and shows the view does not move until `REFRESH`).
- **Refresh:** `REFRESH MATERIALIZED VIEW CONCURRENTLY`, which needs the unique index `(anio_mes, mensajeria_sk, vendedor_sk)` and does not block readers (Metabase) while it runs.
- **Idempotency and its limit:** views are `CREATE OR REPLACE`, the materialized view and its index are `IF NOT EXISTS`. A skipped statement does not pick up a changed definition: after editing the materialized view run `DROP MATERIALIZED VIEW dw.mv_despachos_mes CASCADE;` once and then the cube command; a view whose columns changed also needs a `DROP VIEW` first (same rule as the fact tables, D-23).
- **Alternatives rejected:** materializing every cube object (extra refresh cost and staleness for no gain at this size); one wide cube table loaded by Python (duplicates SQL that the database does well); the PostgreSQL `cube` extension (it is for multidimensional points, not OLAP aggregation).

## D-28 The cube never exposes `pedidos`: it is called `pedidos_producto`
- **Problem:** the fact measure `pedidos` counts the orders that contain a product (D-24), so an order with two products is counted twice when products or categories are added up. A ROLLUP or CUBE that summed `pedidos` over categories would report more orders than exist, silently.
- **Decision:** the cube names the measure `pedidos_producto` (distinct order-product pairs). It is additive over every level of the cube (an order-product pair belongs to exactly one day, product and channel) and equals the number of order lines, 10,979 on the default data. The cube objects have no column called `pedidos`; a test enforces it. The number of orders is `despachos` of `fact_despachos` (**dispatched** orders: 7,421 here, against 7,995 accepted orders, so it is not the number of orders placed).
- **Averages and rates:** conversion rates, `precio_medio_unidad` and the average hours are computed from sums at each level (`sum(compras_click) / sum(visitas)`), never as an average of row-level values. The stored `*_promedio` columns of `mv_despachos_mes` are for reading one row; a dashboard that aggregates several rows must divide the summed hours by the summed `despachos` (or read `v_despachos_rollup`, which does it).
- **Limit:** there is no distinct count of orders per category: it would need `pedido_id` in the activity fact (a finer grain) or a separate order fact, which the questions asked do not need.

## D-29 Confirmed: order count naming, cube outside `dw.run all`, operational notes
- **Order count (confirms D-28):** the cube keeps `pedidos_producto` and no distinct order count is added. The three decision questions of the case (funnel drop-off, products with many views and few sales, slow-dispatch sellers) are answered with events, `unidades`, `monto` and the dispatch measures; none needs the exact number of orders per category. Where a dashboard shows "orders", it uses `despachos` and is labelled as **dispatched orders** (7,421 of 7,995 accepted on the default data). Reversible if a question ever needs it: add an order-level fact (one row per order) instead of changing the activity grain.
- **`python -m dw.run all` does not touch the cube:** `all` runs `ddl`, `dims`, `facts` and `validate`. The cube is built or refreshed by `python -m dw.run cube` or by the last DAG task `refresh_cube`. Why: the cube must only reflect a warehouse that passed validation (D-26), and keeping it a separate step lets the warehouse be reloaded and checked without refreshing the materialized view. After a manual `all`, run `cube` if Metabase must show the new data.
- **Operational notes (also in the README):** (1) on Windows Git Bash prefix the DAG `pytest` command with `MSYS_NO_PATHCONV=1`; (2) `airflow dags test` must be called without a date (D-26); (3) a changed materialized view definition needs a `DROP MATERIALIZED VIEW ... CASCADE` first (D-27).
- **Not verified (limitation):** a DAG run that starts on a fresh stack before NiFi has written raw data is expected to fail in `run_quality` and succeed on one of its two retries (1 minute apart). This path was not observed; if NiFi needs more than about 2 minutes, the first scheduled run fails and the next trigger (manual or the next day) succeeds.

## D-30 Least-privilege roles applied by a `security-init` one-shot, idempotent
- **Decision:** `security-init` (part of `docker compose up`, image `ecommerce-security`) runs `python -m security.roles` after PostgreSQL, MongoDB and the data generators are ready. It creates `nifi_ingest`, `soporte`, `bi_lector`, `respaldo` (PostgreSQL) and `mongo_lector` (MongoDB `read`), then applies `security/sql/cluster.sql`, `marketplace.sql` and `dw.sql`. `CONNECT` is revoked from `PUBLIC` on all four databases, the `public` schemas are closed to `PUBLIC`, and every grant starts with a revoke for the managed roles, so running it again (or after editing the SQL) converges to the same state. The existing owners `marketplace` and `dw` are unchanged (ETL users). Role names are fixed in the SQL; only the passwords come from the environment (`env.example`).
- **Why a one-shot and not `postgres/init`:** the init scripts of the PostgreSQL image run once, on an empty volume and before the tables exist (the generators create them), so they cannot grant on tables and they never run on an existing volume. A one-shot service runs on a from-scratch `up` (verified), re-runs on every `up` and by hand (`docker compose run --rm security-init`), and is covered by tests (it is applied twice and the privilege fingerprint must not change).
- **`bi_lector` and tables created later:** `ALTER DEFAULT PRIVILEGES FOR ROLE dw IN SCHEMA dw` grants `SELECT` on what the ETL creates later (new views, a rebuilt table), so a changed cube needs no new grant. Other roles get nothing automatically: a new OLTP table must be added to `marketplace.sql`.
- **`respaldo`:** the built-in `pg_read_all_data` is exactly what `pg_dump` needs and nothing more; the backup cannot modify anything.
- **Alternatives rejected:** hand-run SQL in the README (not automatic); a shell script with `psql -v` (not testable from pytest); one superuser for every tool (the status quo, rejected by the course requirement).
- **Limit:** the roles protect the databases. MinIO still has one root account (documented in `docs/security.md`, section 6).

## D-31 NiFi connects with a SELECT-only PostgreSQL role and a read-only MongoDB user
- **Decision:** `nifi-init` sets the parameter context from `NIFI_DB_USER` / `NIFI_DB_PASSWORD` (`nifi_ingest`) and `NIFI_MONGO_USER` / `NIFI_MONGO_PASSWORD` (`mongo_lector`) when present, and from the owner credentials otherwise (so the older environments and tests still work). `nifi-init` now also depends on `security-init`.
- **Existing deployments:** NiFi never overwrote parameters of an existing group. `nifi-init` now compares the visible (non-sensitive) parameters with the environment and, when one differs, stops the process group, disables its controller services (NiFi rejects a parameter change while a running processor or an enabled service uses it), updates the context, re-enables and starts. This is what moved the running stack to the new roles: no `down -v`.
- **Verified (observed):** after the switch the `marketplace` database showed connections of `nifi_ingest` only, a row changed in `pedidos` produced a new incremental raw object within 40 s, and MongoDB was extracted again with `mongo_lector` (new `catalogo` and `resenas` objects).
- **Limit:** NiFi never returns sensitive values, so a changed password with the same user is not detected: change the user or redeploy (`down -v`) in that case. The restart also triggers one extra Mongo snapshot in raw, which the quality stage consolidates (R08).

## D-32 Masked views for support and keyed HMAC pseudonymization of buyers in curated
- **Masked views (OLTP):** schema `seguridad`, owned by `marketplace`, `security_barrier`: `v_compradores_enmascarado` (name reduced to initials, email to first letter + domain, malformed emails fully hidden, only the province instead of the address) and `v_pedidos_soporte` (orders with payment method and status). `soporte` has `USAGE` on that schema only, so the base tables answer `permission denied`. The source has no phone column; a phone would keep its last four digits.
- **Pseudonymization:** `quality/pseudonym.py` replaces `comprador_id` (in `pedidos`, `resenas`, `clickstream`) and the id of `compradores` by `comprador_hash`, `HMAC-SHA256(key, "comprador:<id>")` in hex, and drops `nombre`, `correo` and `direccion` from curated. It is applied when writing curated and rejected, after the rules ran on the original values (R06 still flags invalid emails, R10 still requires a buyer). The key is `PSEUDONYM_KEY` (compose default for development, `env.example`); the stage refuses to run without it and writes nothing.
- **Why HMAC and not a plain hash:** buyer ids are small integers; a plain SHA-256 of 2,000 possible values is reversed in milliseconds. With a secret key the pseudonym cannot be recomputed by an outsider, while the controller can still compute it for a known buyer to answer an access or deletion request.
- **DW contract unchanged:** the warehouse never used buyer columns (D-21). After the change `dw.run all` and `validate` pass on the rebuilt curated zone (21 checks) and the cube refreshes.
- **Airflow:** the container receives the same `PSEUDONYM_KEY`, because the DAG task `run_quality` calls `quality.run`.
- **Limits:** the **raw zone is not pseudonymized**: it is the faithful copy NiFi writes, which is what makes the rebuild possible (D-15). It is classified Personal and bounded by the retention policy (D-34). Rotating the key changes every pseudonym, so curated must be rebuilt after a rotation.

## D-33 Backup and restore with SHA-256 manifest, verified before restoring, into scratch targets
- **Backup (`docker compose run --rm backup`):** `pg_dump --format=custom` of `marketplace` and `dw` as `respaldo`, `mongodump --archive --gzip` of `marketplace` as `mongo_lector`, uploaded to `s3://datalake/backups/fecha=YYYY-MM-DD/<backup_id>/` (the id is the UTC timestamp, so keys sort chronologically). `manifest.json` is written **last** and holds, per artifact, SHA-256, size and row or document counts; a backup without a manifest is incomplete and ignored by restore and retention.
- **Restore (`docker compose run --rm restore [--backup-id ID]`):** download, recompute SHA-256 and size, and stop with status 2 on any difference **before touching any database**; then restore into `marketplace_restore` and `dw_restore` (PostgreSQL) and `marketplace_restore` (MongoDB), dropped and recreated each run, and compare counts with the manifest (status 1 on a difference). The code refuses to drop any database whose name does not end in `_restore`. Restoring runs as the administrator because it creates databases; the backup runs read-only.
- **Tests:** unit tests of the checksum, the manifest, the layout and the order of operations (a tampered artifact must not reach the restore functions), and integration tests with the real services: backup, restore with equal counts, live database untouched, a flipped byte in a dump and in the Mongo archive (the command exits 2 and no scratch database exists afterwards) and a manifest with a wrong count.
- **Why a prefix of `datalake` and not another bucket:** the retention command and the layout follow the same `fecha=` convention as the rest; production would use another bucket or provider (limit below).
- **Limits:** backups share the MinIO of the lake (no off-site copy); the manifest is not signed; counts and dump are two reads a moment apart, exact while no load runs. No scheduling: backup is run by hand (an Airflow task would be a three-line addition if wanted).

## D-34 Retention periods enforced by a command, dry run by default
- **Periods:** `raw/` 365 days, `rejected/` 90, `reports/` 180, `backups/` 30 with the latest complete backup always kept, `curated/` unlimited (derived). Age is the `fecha=` partition in the key; objects without a date are never deleted.
- **Command:** `docker compose run --rm retention` lists, `--apply` deletes, `--days raw=30` overrides a zone and `--today YYYY-MM-DD` evaluates another date (to show a deletion in the defense without waiting). A backup older than its period is deleted whole (all its objects), except the latest backup that has a manifest.
- **Known interaction:** the quality stage rebuilds curated from **all** raw objects (D-15) and the Postgres extraction is incremental, so after raw objects expire, a rebuild no longer sees those rows. That is why raw has the longest period; a long-lived deployment would first compact raw into a snapshot (or move the system of record for curated to the OLTP). Documented, not implemented.
- **Not scheduled:** run by hand or from a future Airflow task.

## D-35 Security image built on `postgres:16`; `up` builds it
- **Decision:** `security/Dockerfile` starts from `postgres:16` (so `pg_dump` / `pg_restore` match the server major version), adds Python in a virtualenv and copies `mongodump` / `mongorestore` (static binaries) from the `mongo:7` image. One image serves `security-init`, `backup`, `restore`, `retention` and `security-tests`, like the other stages; `./security` is mounted for edits without a rebuild. The `backup`, `restore` and `retention` services use an `entrypoint`, so extra arguments go straight to the command (`docker compose run --rm retention --apply`).
- **Cost:** `docker compose up -d --build` now also builds this image (about 40 s the first time) because `security-init` is part of `up`; the others are opt-in (profile `security`).
- **Alternative rejected:** `python:3.12-slim` plus the PostgreSQL apt repository (extra network dependency and key handling for the same result).

## D-36 Backups run on demand, not on a schedule (for now)
- **Current state:** `docker compose run --rm backup` is run by hand; no Airflow task or cron creates backups. Restore and retention are also manual commands.
- **Why:** the defense shows backup, restore and the checksum check step by step, and the data is regenerated from seeded sources, so an unscheduled backup loses nothing that cannot be rebuilt.
- **Open:** a weekly backup task (Airflow) is a small, reversible addition if the team decides so. Until then, the 30-day backup retention (D-34) only deletes what was created by hand, and the latest backup is always kept.
- **Metabase (T8):** the plan is to connect Metabase to `dw` with the read-only role `bi_lector`, not with the `dw` owner.

## D-37 Metabase provisioned by a one-shot `metabase-init` through the REST API, idempotent by name
- **Decision:** the `metabase-init` service (image `ecommerce-metabase-tools`, `./metabase`, part of `docker compose up`) runs `python -m metabase.provision` once Metabase is healthy and `security-init` has created `bi_lector`. It (1) creates the admin user with `POST /api/setup` on a fresh instance, or logs in on an existing one, (2) registers the `dw` database and triggers `sync_schema`, (3) creates the collection `Marketplace Grupo 12`, (4) creates or updates the 13 questions and (5) the dashboard with its filters and dashcards, all from `metabase/dashboard/` (one `.json` + one `.sql` per question, plus `dashboard.json` with the filters and the layout).
- **Idempotent by name:** the collection, each card (by name inside the collection), the dashboard and the database connection are looked up and updated in place with `PUT`; dashcards keep their id (a card by its card id, a text box by its text). Verified: two consecutive runs and the integration test give the same database, collection, card, dashboard and dashcard ids and counts (`metabase-tests`); a unit test with an in-memory Metabase also covers an edited SQL file (same ids, new query) and a card deleted by hand (recreated, the rest untouched).
- **Found while testing:** after the setup, Metabase v0.50 keeps returning `setup-token` in `/api/session/properties`, so the token alone does not mean "not set up"; the property `has-user-setup` decides (a second `POST /api/setup` answers HTTP 403). A unit test with a stand-in that behaves this way reproduced it before the fix.
- **Credentials:** the admin user comes from `MB_ADMIN_EMAIL` / `MB_ADMIN_PASSWORD` (development defaults `admin@marketplace.local` / `Marketplace2026!` in `docker-compose.yml` and `env.example`). The site language is Spanish (`site_locale`); anonymous tracking is off.
- **Alternatives rejected:** clicking the dashboard together by hand (not reproducible, it would fail the from-scratch requirement); restoring a dump of the Metabase application database (opaque binary, ties the repository to one Metabase build); `MB_*` environment configuration alone (the OSS edition cannot create questions or dashboards that way).
- **Limit:** a changed admin password in `.env` after the first start makes the login fail (the existing user keeps the old one): change it in Metabase or recreate the volume. Metabase's own application database lives in the `metabase` PostgreSQL database, so `down -v` removes the dashboard and the next `up` provisions it again.

## D-38 Metabase connects to `dw` as `bi_lector`; provisioning does not need the warehouse loaded
- **Decision:** the registered connection ("Marketplace DW") uses the read-only role `bi_lector` created by `security-init` (D-30), with the password from `BI_DB_PASSWORD`; the owner `dw` is never given to Metabase. Every run updates the connection details, so a changed password reaches Metabase on the next `metabase-init`. Verified: the test reads the connection through the API (`user = bi_lector`), the cards run through Metabase with that role, and `DELETE FROM dw.fact_despachos` as `bi_lector` is refused (`InsufficientPrivilege`, tested).
- **Why provisioning is independent of the data:** the warehouse and the cube are built later by the Airflow DAG (or by hand), so on a from-scratch `up` the objects do not exist yet when `metabase-init` runs. The cards are native SQL that only runs when opened, so they are created without the tables; the dashboard shows data as soon as the cube exists, with no second provisioning. Observed from scratch: `metabase-init` finished about 2 minutes after `up -d --build` was started (with the warehouse empty), and after `quality`, `dw` and `dw.run cube` the 59 tests pass and the export is identical to the committed one.
- **Limit:** until the pipeline has run, the cards show an error (relation does not exist) and the filter dropdowns are empty; this is the same first-start window as D-29.

## D-39 Dashboard filters are text variables with dropdowns read from cards, not field filters
- **Decision:** the four filters (`Categoría`, `Canal`, `Mes (AAAA-MM)`, `Mensajería`) are `string/=` dashboard parameters mapped to **text variables** of the native queries (`[[AND p.categoria = {{categoria}}]]`: an optional clause that only applies when the filter has a value). Each dropdown reads its values from a small question ("Valores del filtro ...", `values_source_type: card`), so the lists follow the warehouse (11 categories, 2 channels, 3 months, 4 carriers today) without a hard-coded list.
- **Why not Metabase field filters:** a field filter needs the id of a synced column, and the tables or views may not exist when the dashboard is provisioned (D-38); it also forces unaliased table names in the SQL (the predicate is generated with the table name). Text variables keep the SQL readable, aliased and testable without Metabase (`metabase.definitions.render_sql` applies the same optional-clause rule in the tests).
- **Mapping** (derived from the variables each card declares, so a mapping cannot be forgotten): `Categoría` -> funnel, drop between stages, conversion by channel, products, scatter, monthly sales, sales by category; `Canal` -> funnel, drop between stages, products, scatter; `Mes` -> every card except conversion by channel; `Mensajería` -> slow sellers and carrier times. Tests: every filter is mapped to at least one card, every variable of a SQL file is declared, and a filter changes a result in Metabase (the funnel with `Categoría = Alimentos` has fewer visits than the unfiltered one).
- **Limit:** the filters are single-value (one category or month at a time); the conversion by channel card is not filtered by month because it reads the CUBE view, which has no time level.

## D-40 Dashboard export: normalized JSON through the API, versioned definitions as the source
- **Decision:** Metabase OSS has no serialization export (it belongs to the Enterprise edition), so two things count as the export: the **versioned definitions** in `metabase/dashboard/` (what the provisioning applies, reviewed in git) and `python -m metabase.export` (`docker compose run --rm metabase-export`), which reads the live dashboard, its filters, dashcards and the questions of its collection through the REST API and writes `metabase/export/dashboard-export.json`, committed. The document has no database ids, timestamps or credentials (cards, filters and dashcards refer to each other by name), so it is stable and meaningful in a diff.
- **Checks:** `metabase-export --check` exits 1 when the committed file differs from the live dashboard; an integration test compares the live export with the definitions (same cards, SQL, chart type and filters) and with the committed file. Verified from scratch: the export of a rebuilt stack is byte-identical to the committed one.
- **Alternatives rejected:** `GET /api/dashboard/:id` dumped raw (ids and timestamps change on every rebuild, so the diff is noise); a Metabase application database dump (D-37).

## D-41 Dashboard content rules and known limits
- **Additivity (D-24, D-28, D-29):** no card reads or sums `pedidos`; rates and averages are ratios of sums (`sum(compras_click) / sum(checkouts)`, `sum(horas_despacho) / sum(despachos)`), never an average of stored rates; a test rejects `pedidos` and `avg`/`sum` of the stored `*_promedio` and `tasa_*` columns. `despachos` is always labelled **"Pedidos despachados"** (dispatched orders, 7,421, not placed orders), also checked by a test. Every card reads only `dw.*` objects (the star schema and the cube, tested by parsing the SQL).
- **Cube usage:** the funnel and the drop between stages read `fact_actividad_producto` (so all three filters apply); conversion by channel reads `v_cubo_embudo_cube` (CUBE); monthly sales and sales by category read `v_cubo_ventas_rollup` (ROLLUP, `nivel_tiempo = 'mes'`); slow sellers and carrier times read `mv_despachos_mes` (materialized view, refreshed by the DAG, so it can lag the fact).
- **Thresholds:** "many views" = visits in the top quartile of the products under the current filters (`percentile_cont(0.75)`); "few sales" = lowest units per 100 visits; slow sellers need at least 10 dispatched orders so one late order cannot rank a seller.
- **Metabase extras:** the bundled Sample Database and its example content stay in the instance (not removed, harmless); the dashboard sits in the collection `Marketplace Grupo 12`. The last month in the data (2026-11) ends on the 29th, so its totals are partial.
- **Not done:** a screenshot of the dashboard under `docs/img/` (no browser available in the automation environment); the dashboard was verified through the API (every card executes through Metabase with and without filters) instead.

## D-42 Benchmark harness in its own image and compose profile, isolated objects removed afterwards
- **Decision:** `bench/` is a Python package with its own image (`ecommerce-bench`, same library versions as the other stages) and the compose profile `bench`: `bench` runs the benchmark, `bench-tests` the tests; neither is part of `up`. `./bench` and `./docs` are mounted, so the results land in `docs/benchmarks/` and edits need no rebuild.
- **Isolation:** the harness only creates and drops the database `bench` (PostgreSQL and MongoDB), the Kafka topic `bench-events` and the MinIO prefix `bench/` of the lake bucket. Every create/drop function checks the name (`bench/names.py`) and raises for anything else, so a bug cannot drop `marketplace`, `dw`, `clickstream` or `raw/`. It removes leftovers of a crashed run before it starts, removes everything again in a `finally`, and fails the run if anything is left (`cleanup.leftovers`). Nothing else subscribes to `bench-events` and no NiFi processor reads the prefix.
- **Why not benchmark the production databases:** a benchmark loads, truncates and updates data; running it against `marketplace` would break the data the rest of the platform depends on. The integration test compares `marketplace.pedidos`, the MongoDB `catalogo` and the number of raw objects before and after a run.
- **Cost:** a full run needs the stack up (PostgreSQL, MongoDB, Kafka, MinIO) and shares the Docker VM with NiFi, Airflow and Metabase, which can add noise (limit, D-46).

## D-43 Fair comparison rules: same logical data, idiomatic model per engine, answers verified, no tuning
- **Same logical data:** one seeded generator (`bench/datagen.py`, group seed 417230865) feeds every engine: the same orders, lines, products and events, byte for byte.
- **Idiomatic model per engine:** PostgreSQL stores the normalized model (`pedidos`, `detalle_pedido`, `productos`; JSONB `attrs` with a GIN index); MongoDB stores an order with its lines embedded and a product with a native `attrs` sub-document (wildcard index). Forcing a relational model on MongoDB or documents on PostgreSQL would measure the translation, not the engine. The consequence is visible in the results (the lookup of an order with its lines is one read in MongoDB and a join in PostgreSQL) and is stated in the matrix.
- **Answers are verified:** the aggregation is compared with a ground truth computed in Python (every category and month, to a cent) and the catalog query must return the exact number of products that match; a mismatch raises instead of reporting a time.
- **Durability aligned:** PostgreSQL commits with `synchronous_commit = on` (default); MongoDB writes use `w=1, j=true` (acknowledged after the journal flush) instead of its default of not waiting for the journal. Kafka produces with `acks=all` (one broker).
- **No tuning:** default configuration of every engine, as shipped in the compose images. Indexes are created where the access pattern needs them and that is reported (the plan is recorded: `uses_index`).

## D-44 Measurement method: warm-up, repetitions, median and p95, committed results with the environment
- **Method:** every workload runs a warm-up (default 2 repetitions, discarded) and then 7 measured repetitions (`BENCH_REPETITIONS`, `BENCH_WARMUP`). Workloads that are a single run (bulk insert, aggregation, produce and consume of a batch, Parquet transfer) use one sample per repetition; latency workloads (point lookup, single update, catalog query, produce-to-consume) use one sample per operation, 300 operations per repetition. Median and p95 (linear interpolation) are reported with min, max and mean; the median is what the matrix uses because it is robust to the occasional slow run.
- **Sizes:** 20,000 orders (about 29,000 lines), 5,000 products, 20,000 events, 5 Parquet objects of 200,000 rows; all configurable (`BENCH_ORDERS`, `BENCH_PRODUCTS`, `BENCH_EVENTS`, `BENCH_LAKE_ROWS`, ...) and a `--tiny` profile for the smoke tests.
- **Results as evidence:** `docs/benchmarks/results.json` (with environment: host OS, CPUs and RAM visible to Docker, engine and client versions, sizes, seed, duration), `results.csv` and `results.md` are committed. Every figure in `docs/dbms-selection.md` is resolved from that JSON when the document is generated (D-45). Kafka and MinIO do not report their server version to their clients, so compose passes the image tag (`BENCH_KAFKA_VERSION`, `BENCH_MINIO_VERSION`) and the host OS comes from `BENCH_HOST_OS`.
- **Reproducing:** `docker compose run --rm bench` rewrites the three files; the numbers change from run to run (limit, D-46), the structure and the matrix rules do not.

## D-45 The selection matrix is versioned data; weights, performance scores and labels are enforced by tests
- **Decision:** the matrix lives in `docs/benchmarks/matrix.yml` (criteria, weights per role, a score 1-5 and a one-line justification per cell) and `python -m bench.matrix --write` renders it into `docs/dbms-selection.md` between two markers. A test fails when the document is not the current rendering.
- **Weights describe this project, not the engine's potential:** the data is small, the team has two people and the laptop has 6 GB for everything, so operations and integration weigh more than horizontal scalability. Each role has its own weights (they sum to 100).
- **Performance scores are computed, not typed:** for each workload of the role, the best median scores 5, up to 1.5x slower 4, up to 3x 3, up to 10x 2 and worse 1; the score is the mean over the workloads, rounded half up. A test compares the score written in the matrix with the one the rule gives from `results.json`.
- **Not measured means labelled:** an option with `measured: false` is shown as "(not measured)", its performance justification must start with "Not measured" and no cell of it may cite a measurement; its scores come from documented characteristics of the engine.
- **No fixed outcome:** `chosen` must be the highest weighted total (a tie is an error); the document also reports which single weight, doubled, would change the winner.

## D-46 Known limits of the benchmarks and of the matrix
- One laptop, Docker Desktop VM, one node of each engine, default configuration; the benchmark shares the VM with the rest of the stack (NiFi, Airflow, Metabase, Kafka producer), so absolute numbers are only comparable inside one run.
- Small data (tens of thousands of rows): differences that appear only at millions of rows (column stores, sharding, partitioning) are not measured; they enter the matrix as documented characteristics and are labelled.
- Network latency is the Docker bridge, not a real network; the local filesystem workload reads from the OS page cache and is not equivalent to an object store.
- The PostgreSQL and MongoDB models are not identical by design (D-43); a different model (for example MongoDB with `$lookup` over normalized collections) would give other numbers.
- Alternatives that are not measured (MySQL, ClickHouse, DuckDB, Elasticsearch, RabbitMQ, Redis Streams, HDFS) were scored from documented characteristics; they are labelled and their scores are the weakest part of the matrix.
- Scores 1-5 are a judgment aid: the weights and the bands that turn measurements into a score are explicit so a reader can change them and see the result (`matrix.yml`).

## D-47 Matrix outcome: PostgreSQL JSONB wins the catalog role; MongoDB stays because the case needs a document source
- **Result (committed run, `docs/dbms-selection.md`):** PostgreSQL wins roles 1, 2 and 3, Kafka role 4 and MinIO role 5. Roles 1, 2, 4 and 5 confirm what the platform runs. For role 3 (catalog and reviews) the weighted total is higher for PostgreSQL JSONB with a GIN index than for MongoDB, and doubling any single weight does not change that. The matrix was not adjusted to keep MongoDB: the performance score comes from the rule over the measurements (D-45), the other scores and weights were written before the run.
- **Why MongoDB stays in the platform:** the case is built on heterogeneous sources and the course expects a document store among them; the catalog and reviews are the *source* that NiFi extracts (D-11), the quality stage consolidates their versions (D-15) and the backup covers them (D-33). Replacing it would change the source landscape, not choose where the warehouse reads from, and 500 documents make the measured speed difference irrelevant.
- **For the report:** state both facts, the matrix result and the reason the project keeps MongoDB, instead of presenting the matrix as having chosen it. Open for the team: if the course allowed a PostgreSQL-only catalog the matrix would support it.

## D-48 Technical report in Markdown, PDF built in Docker with pandoc and WeasyPrint, diagrams as hand-written SVG
- **Decision:** the report is `docs/report/informe-tecnico.md` (Spanish, the course language; the technical artifacts of the repository stay in English). The PDF is built by `docker compose run --rm --build report` (profile `report`): a small image (`docs/report/Dockerfile`, `python:3.12-slim` with `pandoc`, `weasyprint==62.3` and DejaVu fonts) converts Markdown to HTML with pandoc (`--toc`, `report.css`) and the HTML to PDF with WeasyPrint. Nothing is installed on the host.
- **Why this option:** it needs no LaTeX (a TeX Live image is several GB and slow to build), no headless browser (Chromium in a container is heavier and its flags change between versions) and no Word processor, and it uses CSS for the page layout (A4, page numbers, tables that do not split rows). Versions of the Python package are pinned; the base image and the Debian packages are not (limit: a rebuild months later may change the pagination slightly, the content does not change).
- **Pinned versions:** `weasyprint==62.3` needs `pydyf==0.10.0`; with the newer `pydyf` that pip resolves by default, the PDF step fails with `AttributeError: 'super' object has no attribute 'transform'` (observed). Both are pinned in the Dockerfile.
- **Diagrams:** `docs/report/img/arquitectura.svg` and `modelo-dimensional.svg` are written by hand, committed, and readable in any browser and in the PDF (WeasyPrint renders SVG images). Mermaid was not used for the report because rendering it needs a browser; `docs/dw-model.md` keeps its Mermaid ER diagram for reading on a Git host.
- **Checks:** `bash scripts/tests/test_report_source.sh` (no Docker) fails if a section required by the course is missing, an image does not exist, the team or the matrix result is absent, or the text carries a tool attribution. The generated `informe-tecnico.pdf` is committed so it can be delivered without building it.
- **Alternatives rejected:** pandoc with LaTeX (`pandoc/latex`, large), a Chromium print-to-PDF container (heavy), writing the report in a word processor (not reproducible, not diffable).

## D-49 Clean-run test as a versioned shell script with tested helpers; summary committed, full log ignored
- **Decision:** `scripts/clean_run.sh` (POSIX shell, runs in Git Bash, WSL and Linux) rebuilds the platform from nothing and checks it: `docker compose down -v --remove-orphans`, `up -d --build`, wait for 7 healthy services and 6 one-shot jobs with exit 0, wait for the first raw objects of every source, wait until NiFi has consumed the Kafka backfill, trigger `marketplace_pipeline` with its own run id and wait for `success`, `dw.run validate` and row counts as `bi_lector`, Metabase health and `metabase-export --check`, then the eight test suites (generators, lake, quality, dw, Airflow DAG, security, Metabase, bench). Every phase is timed; the summary table is written to `docs/clean-run/clean-run-<date>.md` (committed) and the full output to `docs/clean-run/clean-run-<date>.log` (git-ignored: it is large and holds container output). The first four phases are fatal (nothing after them means anything); a failing later phase is recorded and the run continues so one run lists every failure. Exit status 0 / 1 (a phase failed) / 2 (a fatal phase failed). It ends with the stack up and loaded; it is destructive by design (`down -v`).
- **Tested helpers:** the parsing and formatting logic (durations, pytest summaries, the Airflow run state, the Kafka lag, the phase result line, the summary table, `wait_until`) lives in `scripts/lib/clean_run_lib.sh` with 33 checks in `scripts/tests/test_clean_run_lib.sh` (plain bash, no Docker; RED observed before each helper existed). The script itself is the integration test and was run for real.
- **Observed (02/12/2026, images already built, 24 CPUs and 7.2 GB RAM for Docker):** total 6 min 18 s, every phase passed (table in `docs/clean-run/`). `down -v` 6 s, `up -d --build` 38 s (compose already waits for the health conditions), 3 min from `up` until the warehouse has data (most of it is the wait for the Kafka backfill), the eight suites about 3 min (lake 1 min 24 s is the longest). A first pull of the images on a new machine is not included and was not measured.
- **Defects found while preparing it (both fixed):** (1) the first version waited for the DAG with `airflow dags state <dag> <run id>`, but that command takes an execution date, not a run id; the script waited until it was stopped by hand. It now reads `airflow dags list-runs` (`parse_run_state`). (2) the DAG is unpaused, so the scheduler ran it by itself as soon as the first raw objects existed: that run validated an incomplete lake (107,943 clickstream events read while Kafka held about 115,000 plus live events). The validation compares the warehouse with curated, not with Kafka, so it passed. The script now waits until the consumer group `nifi-raw` lags by fewer than 1000 messages (live events add about 2 per second, so the lag is never exactly 0) and one more minute for the last merge before it triggers its own run. The README notes that the first scheduled run after `up` can see a partial backfill.
- **State after the run:** the test suites write to the live stack (the lake tests update a PostgreSQL row, the quality and dw tests rewrite curated and the day's reports), so counts after the run differ slightly from the counts the pipeline phase saw (for example 46,533 activity rows in the pipeline phase and 46,687 after the tests, because the live producer keeps adding events). Both are valid; the committed summary shows the first.
- **Not done:** a PowerShell twin (Git Bash is the supported shell; `bash scripts/clean_run.sh` also works from PowerShell when Git for Windows is installed), a cold-image timing, and a check of the Metabase dashboard in a browser.

## D-50 `minio-init` retries the first connection; PostgreSQL host port configurable; individual IDs out of the published documents
- **Decision:** `minio-init` retries `mc alias set` up to 30 times, one second apart, before creating the bucket. The PostgreSQL host port is `${POSTGRES_PORT:-5432}`. The two student IDs are no longer written in the README, `env.example`, `bench/config.py`, the technical report (text and PDF) or the tests; they stay only in `generators/config.py`, where the seed is derived (the course requires a seed derived from them), and the published seed is the sum.
- **Evidence:** from-scratch starts in an isolated copy (project name `iswtest`, no fixed container names, PostgreSQL on 15432) failed twice out of three times at `minio-init` with `connection refused`. The Bitnami MinIO image starts a temporary server for its first-run setup (it passes the health check), stops it and starts it again about 0.3 s later; `minio-init` started inside that gap. It only happens on an empty volume; the clean run of 02/12/2026 passed by timing.
- **Port conflict:** on the author's machine another project's PostgreSQL container publishes 5432 whenever Docker Desktop starts, so the default port can be taken by something unrelated to this project.
- **Alternatives rejected:** a `sleep` before `mc` (hides the race, still a guess), a healthcheck that parses MinIO's start-up log (fragile), publishing no PostgreSQL port (the README, the demo and the tests use `localhost:5432`).
- **Not done:** the other host ports stay fixed (only PostgreSQL collided); the retry was verified by five consecutive from-scratch starts with the changed compose (all passed, 42-48 s, `minio-init` exit 0), not by forcing the race.
