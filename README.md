# ecommerce-lakehouse-pipeline

Data platform for the ISW-623 Advanced Databases final project (Group 12, case: e-commerce marketplace).

Pipeline: sources -> Apache NiFi -> MinIO data lake -> quality checks -> PostgreSQL star schema -> Airflow -> OLAP cube -> Metabase.

Status: environment (T1), seeded data generators (T2), NiFi ingestion to the raw zone (T3), the quality stage to curated/rejected (T4), the star-schema data warehouse (T5) the Airflow pipeline with the OLAP cube (T6), security (T7: roles, masking, pseudonymization, backup and restore with checksum, retention) the Metabase dashboard with its decision sheet (T8) and the benchmarks with the weighted DBMS selection matrix (T9) are in place.

## Quick start

Requirements: Docker with Compose v2+ and about 6 GB of RAM available to Docker. On Windows, start Docker Desktop first and check that `docker info` succeeds.

Design decisions and deviations from the usual setup (ports, images, date format) are logged in [`docs/decisions.md`](docs/decisions.md).

```bash
docker compose up -d --build     # builds images and starts everything from scratch
docker compose ps                # wait until services show "healthy"
```

No `.env` file is required: `docker-compose.yml` falls back to the development defaults listed in `env.example`. To override anything, `cp env.example .env` and edit it.

The first start pulls several GB of images and takes a few minutes (NiFi is the slowest, about 1-2 min after its container starts). The `generators` container loads the data and exits; `producer` keeps running and streams live clickstream events.

## Services

| Service | URL / port (host) | Credentials (defaults) |
|---|---|---|
| NiFi | http://localhost:8080/nifi (plain HTTP, no login) | - |
| Airflow | http://localhost:8081 | `admin` / `admin` |
| Metabase | http://localhost:3030 (container port 3000; change with `METABASE_PORT`) | `admin@marketplace.local` / `Marketplace2026!` (created by `metabase-init`) |
| MinIO console | http://localhost:9001 | `minioadmin` / `minioadmin_dev` |
| MinIO S3 API | http://localhost:9000, bucket `datalake` | same as above |
| PostgreSQL | `localhost:5432`, databases `marketplace`, `dw`, `airflow`, `metabase` | per database, see `env.example` |
| MongoDB | `localhost:27017`, database `marketplace` | `mongo` / `mongo_dev` (auth db `admin`) |
| Kafka | `localhost:9094` from the host, `kafka:9092` inside Docker; topic `clickstream` | no auth |

### Host port map

Every published port is listed here on purpose. Ports that differ from the tool's usual default are marked.

| Host port | Container | Service | Note |
|---|---|---|---|
| 5432 | 5432 | PostgreSQL | default |
| 27017 | 27017 | MongoDB | default |
| 9094 | 9094 | Kafka (external listener) | **non-default**: 9092 stays internal to the Docker network |
| 9000 | 9000 | MinIO S3 API | default |
| 9001 | 9001 | MinIO console | default |
| 8080 | 8080 | NiFi UI (HTTP) | default |
| 8081 | 8080 | Airflow UI | **non-default**: 8080 is taken by NiFi |
| 3030 | 3000 | Metabase | **non-default**: 3000 is often taken by local dev servers (`METABASE_PORT`) |

If a host port is busy on your machine, override it in `.env` where a variable exists, and record the change in `docs/decisions.md`.

All credentials are development values defined in `env.example` (copy it to `.env` to change them). The MinIO image is a pinned, frozen Bitnami build (2025.4.22, the last release with the full web console) because upstream `minio/minio` images are no longer published on Docker Hub.

## Source data (generated, seeded)

The group seed is `208540405 + 208690460 = 417230865` (`generators/config.py`; override with the `SEED` variable). The same seed always produces the same data. The reference date is fixed to 2026-11-30 and the activity window is the 90 days before it.

| Source | Content |
|---|---|
| PostgreSQL `marketplace` | `categorias`, `vendedores`, `compradores`, `productos`, `pedidos`, `detalle_pedido`, `pagos` (all with `created_at` / `updated_at`; payments hold method and status only, never card data) |
| MongoDB `marketplace` | `catalogo` (attributes vary by category) and `resenas` |
| `data/csv/` | `envios.csv`, `mensajerias.csv` (mounted read-only into NiFi at `/data/csv`) |
| Kafka `clickstream` | JSON events `view`, `add_to_cart`, `checkout`, `purchase`; 90-day backfill on first start, then live |

A few controlled dirty records are injected on purpose (invalid amounts, malformed emails, inconsistent channel casing, out-of-range review scores, reviews of unknown products, deliveries before dispatch, duplicate clickstream events). Counts are configurable in `generators/config.py`.

Useful commands:

```bash
docker compose exec postgres psql -U marketplace -d marketplace -c "select count(*) from pedidos"
docker compose exec mongo mongosh -u mongo -p mongo_dev --authenticationDatabase admin marketplace --eval "db.resenas.countDocuments()"
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic clickstream --from-beginning --max-messages 3
```

Re-running `docker compose up -d` is safe: every load is idempotent and the clickstream backfill is skipped when the topic already has data. `docker compose down -v` removes all volumes for a clean start.

## Ingestion (NiFi -> raw)

`nifi-init` (a one-shot container) uploads `nifi/flows/ingest-to-raw.json` to NiFi the first time the stack starts, sets the parameters from the environment, enables the controller services and starts everything. Nothing has to be clicked. It is idempotent: `docker compose up -d` again finds the existing process group and only makes sure it is running. See D-13 in `docs/decisions.md`.

Open http://localhost:8080/nifi: the root canvas holds the process group `ingest-to-raw` with one child group per source.

| Group | Flow | Schedule | Incremental? |
|---|---|---|---|
| `postgres` | one `QueryDatabaseTableRecord` per table (7), Maximum-value Column `updated_at` -> `UpdateAttribute` (path) -> `PutS3Object` | every 30 s | **yes**: NiFi keeps the largest `updated_at` as state; a run with no changes writes nothing |
| `mongo` | `GetMongo` (`catalogo`, `resenas`) -> `ConvertRecord` (JSON array to JSON Lines) -> `PutS3Object` | once at start, then every 24 h | no: full daily snapshot (limitation, D-11) |
| `csv` | `ListFile` + `FetchFile` on `/data/csv` -> `ConvertRecord` (CSV to JSON Lines) -> `PutS3Object` | listing every 60 s | each file version is ingested once (listing state) |
| `kafka` | `ConsumeKafkaRecord_2_6` (`clickstream`, group `nifi-raw`, earliest) -> `MergeRecord` -> `PutS3Object` | consumes continuously; batch closes at 500 events or 60 s | offsets (consumer group) |

Raw zone path convention (ingestion date, ISO, see D-07 and D-08), JSON Lines everywhere (D-09):

```
s3://datalake/raw/<source>/<entity>/fecha=YYYY-MM-DD/<entity>_<timestamp>_<uuid8>.json
s3://datalake/raw/postgres/pedidos/fecha=2026-11-30/pedidos_20261130T071021011_da2e422c.json
```

`<source>` is `postgres`, `mongo`, `csv` or `kafka`; `<entity>` is the table, collection, file name or topic. Connection settings and credentials are parameters of the context `ingest-to-raw-params` (sensitive ones are never stored in the exported JSON). The flow is built from `#{minio.endpoint}`, `#{postgres.url}`, `#{kafka.bootstrap}` and so on, so changing a value in `.env` and re-creating `nifi-init` on a fresh NiFi is enough.

Verify what landed (counts per source, MinIO console at http://localhost:9001 shows the same):

```bash
docker compose run --rm minio-init 'mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" > /dev/null && mc ls --recursive local/datalake/raw | head -40'
docker compose logs nifi-init                      # deployment log
docker compose run --rm --build lake-tests         # automated checks, incl. the incremental run
```

Check incrementality by hand: update a row, wait up to 30 s, and a small new object appears next to the first (full) one.

```bash
docker compose exec postgres psql -U marketplace -d marketplace -c "update pedidos set updated_at = now() at time zone 'utc' where id = 1"
```

### Changing and re-exporting the flow

The committed JSON is the source of truth that `nifi-init` deploys. Two ways to change it:

1. **In the UI:** edit the `ingest-to-raw` group at http://localhost:8080/nifi, then right-click the group -> *Download flow definition* -> *Without external services* and overwrite `nifi/flows/ingest-to-raw.json` (NiFi leaves sensitive values out). Check `git diff` for secrets before committing; `docker compose run --rm lake-tests pytest -q -m "not integration"` fails if a development secret slips in.
2. **In code:** edit `nifi/tools/build_flow.py` and regenerate. This builds the group in the running NiFi (deleting the deployed copy first), validates it, exports it and removes the temporary copy:

   ```bash
   docker compose run --rm --build --entrypoint python nifi-init build_flow.py --replace
   docker compose run --rm nifi-init        # deploys the new export again (sets secrets, starts processors)
   ```

To start the ingestion over from nothing: `docker compose down -v` (this also clears NiFi's incremental state, so everything is extracted again).

## Tests

Strict TDD with pytest. Data generators (PostgreSQL and MongoDB integration tests run too because compose starts them):

```bash
docker compose run --rm generators pytest -q
```

Ingestion layer (NiFi deployment logic, exported flow definition, and the lake itself: paths, JSON Lines, completeness, incremental extraction). The integration part needs the stack up and takes about 3-4 minutes because it waits for NiFi runs:

```bash
docker compose run --rm --build lake-tests                                    # everything
docker compose run --rm --build lake-tests pytest -q -m "not integration"     # unit + flow definition only (seconds)
```

## Quality (raw -> curated / rejected)

The `quality` package applies documented rules (reject, correct, flag) to the raw zone and writes Parquet to `curated/` (partitioned by business date), the rejected rows with their reason to `rejected/`, and a report to `reports/quality/`. Rules, expected counts and how to add one: [`docs/quality-rules.md`](docs/quality-rules.md); decisions D-15 to D-19 in `docs/decisions.md`. Each entity is rebuilt from all its raw objects, so running the stage twice gives the same result.

```bash
docker compose run --rm --build quality                                   # raw -> curated / rejected + report (needs NiFi raw data)
docker compose run --rm quality python -m quality.run --entity pedidos    # one entity
docker compose run --rm quality-tests                                     # unit + integration tests (about 20 s)
docker compose run --rm quality-tests pytest -c quality/pytest.ini -q quality/tests -m "not integration"
```

Outputs (browse them in the MinIO console, bucket `datalake`): `curated/pedidos/fecha=2026-09-01/part-0000.parquet`, `rejected/pedidos/fecha=<run date>/part-0000.parquet`, `reports/quality/fecha=<run date>/quality_report.json`. No new host port.

## Data warehouse (curated -> star schema)

The `dw` package builds a star schema in PostgreSQL (database `dw`, schema `dw`) from the curated zone: dimensions `dim_tiempo`, `dim_producto`, `dim_vendedor`, `dim_canal`, `dim_mensajeria` (surrogate keys, unknown member `-1`) and two facts with additive measures: `fact_actividad_producto` (grain day x product x seller x channel: funnel counts, units, amount) and `fact_despachos` (grain one dispatched order: dispatch and delivery hours). No buyer personal data is loaded. Model, grain, measures, queries and how to change the grain: [`docs/dw-model.md`](docs/dw-model.md); decisions D-20 to D-25 in `docs/decisions.md`.

Dimensions are upserted (surrogate keys never change) and facts are fully reloaded in one transaction, so running it twice gives the same rows. `validate` compares the warehouse with curated (totals of `monto`, `unidades`, events per type, dispatches, dimension row counts) and exits with status 1 on any difference.

```bash
docker compose run --rm quality                                  # the curated zone must exist
docker compose run --rm --build dw                               # DDL + dimensions + facts + validation
docker compose run --rm dw python -m dw.run validate             # only validate (also writes reports/dw/fecha=<date>/validation.json)
docker compose run --rm dw python -m dw.run facts                # one step: ddl | dims | facts | validate | all
docker compose exec airflow python -m dw.run all                 # same code inside Airflow (does not refresh the cube: run `cube` after it, D-29)
docker compose run --rm dw-tests                                 # unit + integration tests
docker compose run --rm dw-tests pytest -c dw/pytest.ini -q dw/tests -m "not integration"   # unit tests only (seconds)
docker compose exec postgres psql -U dw -d dw -c "select * from dw.fact_despachos limit 5"
```

No new host port: the warehouse lives in the existing PostgreSQL (`localhost:5432`, user `dw`, password `dw_dev` by default).

## Pipeline (Airflow) and OLAP cube

The DAG `marketplace_pipeline` chains the whole back end: `run_quality` -> `load_dimensions` -> `load_facts` -> `validate_warehouse` -> `refresh_cube`. Each task calls the same Python function you can run by hand, so the DAG adds scheduling, retries and a run history, not new logic. `validate_warehouse` fails the run when the warehouse does not match curated, and then the cube is not refreshed. Schedule `@daily`, no catch-up, one run at a time. Design in `docs/decisions.md` D-26.

The DAG is created unpaused: shortly after `docker compose up -d --build` (once NiFi has written raw data) the scheduler runs it once by itself. To run it again:

- **UI:** open http://localhost:8081 (`admin` / `admin`), find `marketplace_pipeline` and press the play button (*Trigger DAG*); the *Graph* tab shows each task turning green.
- **CLI:** `docker compose exec airflow airflow dags trigger marketplace_pipeline`, then `docker compose exec airflow airflow dags list-runs -d marketplace_pipeline`. A synchronous run in the terminal: `docker compose exec airflow airflow dags test marketplace_pipeline` (without a date).

The cube is a set of views and one materialized view over the facts (`dw/sql/cube.sql`, D-27, D-28, `docs/dw-model.md`): `v_cubo_ventas_rollup` (`ROLLUP` year > month > day x category), `v_cubo_embudo_cube` (`CUBE` channel x category: funnel and conversion rates), `mv_despachos_mes` (materialized: dispatch hours per month, carrier and seller) and `v_despachos_rollup` (`ROLLUP` month > carrier). Subtotal rows are labelled with `nivel_*` columns built with `GROUPING()`.

```bash
docker compose exec airflow python -m dw.run cube                  # create / refresh the cube objects by hand (prints rows per object)
docker compose exec postgres psql -U dw -d dw -c "select nivel_tiempo, nivel_categoria, monto, unidades from dw.v_cubo_ventas_rollup where nivel_tiempo = 'total'"
docker compose exec postgres psql -U dw -d dw -c "select * from dw.v_cubo_embudo_cube where nivel = 'canal'"
docker compose exec postgres psql -U dw -d dw -c "select * from dw.v_despachos_rollup where nivel = 'total'"
docker compose exec airflow python -m pytest -q /opt/airflow/dags/tests     # DAG integrity tests (parse only, nothing runs)
docker compose run --rm dw-tests                                            # includes the cube tests
```

On Windows with Git Bash, prefix the `pytest` line with `MSYS_NO_PATHCONV=1` (otherwise the path is rewritten). The Airflow image installs `pytest` for these tests. If you add or rename a DAG file, `docker compose exec airflow airflow dags reserialize` makes the scheduler see it at once (otherwise it takes up to 5 minutes).

## Security

Least-privilege roles, masked views, pseudonymization, backup and restore with SHA-256 checksum and a retention policy. Data classification and the justification under Ley N.º 8968: [`docs/security.md`](docs/security.md); decisions D-30 to D-35 in `docs/decisions.md`.

`security-init` is part of `docker compose up -d` (it runs after the sources are loaded and is idempotent, so it also applies to an existing volume). It creates `nifi_ingest` (SELECT on the OLTP tables, used by NiFi), `soporte` (only the masked views), `bi_lector` (read-only on the warehouse, for Metabase), `respaldo` (read-only, used by the backup) and the MongoDB user `mongo_lector`; `PUBLIC` has no access. Buyer identifiers in curated are replaced by a keyed HMAC-SHA256 (`PSEUDONYM_KEY`, development default in `env.example`) and name, email and address are dropped.

```bash
# roles: what each one can and cannot do (passwords in env.example)
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select * from seguridad.v_compradores_enmascarado limit 3"
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select correo from public.compradores limit 1"      # permission denied
docker compose exec -e PGPASSWORD=bi_lector_dev postgres psql -h 127.0.0.1 -U bi_lector -d dw -c "delete from dw.fact_despachos"                          # permission denied
docker compose run --rm security-init                      # re-apply the roles by hand (idempotent)

# backup -> MinIO backups/fecha=YYYY-MM-DD/<id>/ with manifest.json (sha256, sizes, row counts)
docker compose run --rm --build backup
# restore: verifies every SHA-256 BEFORE restoring, restores into marketplace_restore / dw_restore / Mongo marketplace_restore, compares counts
docker compose run --rm restore                            # the latest backup; --backup-id <id> for another one
docker compose exec postgres psql -U postgres -d dw_restore -c "select count(*) from dw.fact_despachos"

# tamper test: corrupt one byte of the latest dw.dump in MinIO (the original is kept as dw.dump.orig), restore must refuse, then undo
docker compose run --rm --entrypoint python restore -m security.tamper
docker compose run --rm restore                            # CHECKSUM MISMATCH, exit status 2, no scratch database touched
docker compose run --rm --entrypoint python restore -m security.tamper --undo

# retention: raw 365 d, rejected 90 d, reports 180 d, backups 30 d (the latest backup is always kept)
docker compose run --rm retention                          # dry run: shows what would be deleted
docker compose run --rm retention --today 2027-03-15       # evaluate the policy at another date
docker compose run --rm retention --apply                  # delete

docker compose run --rm security-tests                     # unit + integration tests (roles, masking, backup, restore, tamper, retention)
```

Run `docker compose run --rm --build backup` once before the demo so the latest backup is current. On Windows Git Bash, prefix commands that carry container paths (such as `pytest -c security/pytest.ini ...`) with `MSYS_NO_PATHCONV=1`.

## Dashboard (Metabase)

URL: **http://localhost:3030** (user `admin@marketplace.local`, password `Marketplace2026!`, development defaults from `env.example`: `MB_ADMIN_EMAIL`, `MB_ADMIN_PASSWORD`). Open the collection *Marketplace Grupo 12* and the dashboard *Marketplace: decisiones comerciales*.

It is provisioned automatically: the one-shot `metabase-init` (part of `docker compose up -d --build`) creates the admin user, registers the warehouse `dw` as the read-only role `bi_lector` (never the owner), syncs the schema and creates or updates the questions and the dashboard from the versioned files in `metabase/dashboard/`. It is idempotent (everything is matched by name and updated in place) and does not need the data: the cards show data as soon as the pipeline has built the warehouse and the cube (the DAG does it by itself after `up`, or run `quality`, `dw` and `dw.run cube` as in the sections above). Decisions D-37 to D-41 in `docs/decisions.md`.

| Question of the case | Cards (chart type, source) |
|---|---|
| 1. Where does the funnel drop? | Funnel (funnel, fact), drop between stages (stacked bar, fact), conversion by channel (bar, `v_cubo_embudo_cube`) |
| 2. Many views, few sales? | Top-quartile products with fewest units per 100 visits (table, fact + `dim_producto`), visits vs units per product (scatter) |
| 3. Slow-dispatch sellers? | Ten slowest sellers (bar, `mv_despachos_mes`), dispatch and delivery hours per carrier (bar) |
| Context | Monthly sales (line) and sales by category (bar), both from `v_cubo_ventas_rollup` |

Four filters, wired to the cards that can use them: **Categoría**, **Canal**, **Mes (AAAA-MM)** (funnel, products, sales, dispatch) and **Mensajería** (dispatch). Their dropdowns read the values from the warehouse. "Pedidos despachados" means orders with a shipment, not orders placed.

The three findings with figures, actions and limits are in [`docs/decision-sheet.md`](docs/decision-sheet.md) (Spanish).

```bash
docker compose run --rm metabase-init                      # provision again by hand (idempotent; also what `up` runs)
docker compose run --rm metabase-export                    # dump the live dashboard to metabase/export/dashboard-export.json (committed)
docker compose run --rm metabase-export --check            # exit 1 when the committed export differs from the live dashboard
docker compose run --rm metabase-tests                     # unit + integration tests (needs the warehouse and the cube loaded)
```

Metabase OSS has no built-in export, so the export is that normalized JSON plus the versioned definitions (D-40). On Windows Git Bash, prefix `docker compose run ... pytest -c metabase/pytest.ini ...` commands that carry container paths with `MSYS_NO_PATHCONV=1`. The admin password is only applied on the first start of a volume: to change it later, change it in Metabase or recreate the volume.

## Benchmarks and DBMS selection

The course asks for a weighted decision matrix that justifies every engine with the team's own measurements. The `bench` package measures PostgreSQL against MongoDB on the same seeded data (bulk insert of orders, lookup of an order with its lines, aggregation by category and month, catalog query on variable attributes, single update), Kafka ingestion and produce-to-consume latency (with PostgreSQL and MongoDB inserting the same events for context), and MinIO against the local filesystem for Parquet objects. Each workload runs a warm-up and then repeated measurements and reports median and p95. The results are committed in [`docs/benchmarks/`](docs/benchmarks/) (`results.json`, `results.csv`, `results.md`, with the host OS, CPUs, RAM and engine versions) and the matrix, its weights, scores and alternatives are in [`docs/dbms-selection.md`](docs/dbms-selection.md). Decisions D-42 to D-46 in `docs/decisions.md`.

It is opt-in (profile `bench`) and only touches its own objects: database `bench` (PostgreSQL and MongoDB), topic `bench-events` and the MinIO prefix `bench/`, all removed when it ends; production data is never used.

```bash
docker compose up -d                                                   # the stack must be running (PostgreSQL, MongoDB, Kafka, MinIO)
BENCH_HOST_OS="Windows 11" docker compose run --rm --build bench       # full run (a few minutes), rewrites docs/benchmarks/results.{json,csv,md}
docker compose run --rm bench python -m bench.run --tiny               # smoke run in seconds, writes nothing
docker compose run --rm bench python -m bench.run --only pg_mongo --no-write   # one group: pg_mongo | events | lake
BENCH_ORDERS=50000 BENCH_REPETITIONS=5 docker compose run --rm bench python -m bench.run --out /tmp/bench-50k   # other sizes (see bench/config.py)
docker compose run --rm bench python -m bench.matrix --write           # re-render the matrix tables into docs/dbms-selection.md
docker compose run --rm bench python -m bench.matrix --check           # exit 1 if the matrix is invalid or the document is stale
docker compose run --rm bench-tests                                    # unit + integration tests (tiny sizes; checks the cleanup and that production data is untouched)
docker compose run --rm bench-tests pytest -c bench/pytest.ini -q bench/tests -m "not integration"   # unit tests only (seconds)
```

`BENCH_HOST_OS` is only a label for the results file (a container cannot see the host OS). On Windows Git Bash prefix the commands that carry container paths with `MSYS_NO_PATHCONV=1`. Numbers change from run to run; commit a new `results.*` only together with `python -m bench.matrix --write` (the tests check that the document, the CSV and the markdown match the JSON and that the performance scores follow the rule over the measurements).

## Layout

```
docker-compose.yml     whole environment
env.example            all credentials and tunables
postgres/init/         creates the four databases and owner users
generators/            seeded generators, loaders and Kafka producer (+ tests)
nifi/                  NiFi image with the PostgreSQL JDBC driver
nifi/flows/            exported flow definition (ingest-to-raw.json)
nifi/tools/            nifi-init (deployment), build_flow.py (flow builder/exporter) and their tests
airflow/               Airflow image, DAG marketplace_pipeline in airflow/dags (+ dags/tests)
quality/               quality stage (rules, Parquet writer, report) and its tests; mounted into Airflow
dw/                    star schema DDL, loaders, validation, OLAP cube SQL (sql/cube.sql) and tests; mounted into Airflow
security/              roles and masked-view SQL (sql/), backup, restore, retention and their tests (profile `security`)
metabase/              Metabase provisioning (provision.py), dashboard definitions (dashboard/), export (export/) and tests
bench/                 benchmark harness (workloads, runner, statistics), matrix computation and tests (profile `bench`)
data/csv/              generated CSV sources
docs/                  design decisions log, security and data classification (security.md), models, decision sheet (decision-sheet.md), DBMS selection matrix (dbms-selection.md) and benchmark results (benchmarks/) (and later the report)
```
