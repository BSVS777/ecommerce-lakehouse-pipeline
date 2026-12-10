# ecommerce-lakehouse-pipeline

Data platform for the ISW-623 Advanced Databases final project (Group 12, case: e-commerce marketplace).

Pipeline: sources -> Apache NiFi -> MinIO data lake -> quality checks -> PostgreSQL star schema -> Airflow -> OLAP cube -> Metabase.

Status: complete. Environment, seeded data generators, NiFi ingestion to the raw zone, the quality stage, the star-schema data warehouse, the Airflow pipeline with the OLAP cube, security (roles, masking, pseudonymization, backup and restore with checksum, retention), the Metabase dashboard with its decision sheet, the benchmarks with the weighted DBMS selection matrix, the clean-run test and the technical report are in place. The demo video is recorded by the team from [`docs/demo-script.md`](docs/demo-script.md).

## Prerequisites

| Need | Detail |
|---|---|
| Docker | Docker Desktop (Windows, macOS) or Docker Engine, with **Compose v2** (`docker compose`). **On Windows start Docker Desktop first** and check that `docker info` succeeds (D-04). |
| Memory | The whole stack uses about 4.5 GB of RAM (NiFi 1.4 GB, Airflow 1.0 GB, Metabase 0.75 GB, Kafka 0.36 GB, MinIO 0.23 GB, MongoDB 0.17 GB, PostgreSQL 0.11 GB). Give Docker at least 6 GB; the committed runs used a VM with 7.2 GB. |
| Disk | Several GB for images (the largest are NiFi 3.3 GB, Airflow 2.1 GB, MongoDB 1.2 GB and Metabase 1.2 GB) plus the data volumes. |
| Free host ports | 5432, 27017, 9094, 9000, 9001, 8080, 8081 and 3030 (map in [Host port map](#host-port-map)). |
| Shell | Any shell for `docker compose`; **Git Bash, WSL or Linux** for `scripts/clean_run.sh` and the shell tests. |
| Network | Needed on the first start to pull the images. |

## Quick start

Design decisions and deviations from the usual setup (ports, images, date format) are logged in [`docs/decisions.md`](docs/decisions.md).

```bash
docker compose up -d --build     # builds images and starts everything from scratch
docker compose ps                # services show "healthy"; one-shot jobs show "exited (0)"
```

No `.env` file is required: `docker-compose.yml` falls back to the development defaults listed in `env.example`. To override anything, `cp env.example .env` and edit it.

Times observed in the clean-run test of 02/12/2026 (Windows 11, Docker Desktop with 24 CPUs and 7.2 GB, images already pulled and built; [`docs/clean-run/`](docs/clean-run/clean-run-2026-12-02.md)). The first start on a new machine also pulls several GB of images, which is not included here:

| Step | Time |
|---|---|
| `docker compose down -v` | 6 s |
| `docker compose up -d --build` returns (compose waits for the health checks and for the one-shot jobs) | 38 s |
| Raw data of every source in the lake (NiFi) | 19 s more |
| NiFi consumes the 90-day Kafka backfill (about 115,000 events) | about 1 min 15 s more |
| DAG `marketplace_pipeline` (quality, dimensions, facts, validation, cube) | 38 s |
| **From `up` until the dashboard and the warehouse have data** | **about 3 min** |
| The eight test suites | about 3 min |

The `generators` container loads the data and exits; `producer` keeps running and streams live clickstream events. The DAG is unpaused, so after `up` the scheduler runs it once by itself; if that run starts while NiFi is still ingesting the Kafka backfill it validates a partial lake (a later run, or `airflow dags trigger marketplace_pipeline`, fixes it, see D-49). Open Metabase (http://localhost:3030) once the DAG has succeeded.

To check the whole platform from nothing with one command (it deletes the volumes of this project and ends with the stack up and loaded):

```bash
bash scripts/clean_run.sh        # about 6 min; writes docs/clean-run/clean-run-<date>.md
```

## How to run each stage

| Stage | Command | Section |
|---|---|---|
| Everything up | `docker compose up -d --build` | [Quick start](#quick-start) |
| Source data | `docker compose run --rm generators pytest -q` (the loads run on `up`) | [Source data](#source-data-generated-seeded) |
| Ingestion (NiFi to raw) | automatic (`nifi-init`); `docker compose run --rm --build lake-tests` | [Ingestion](#ingestion-nifi---raw) |
| Quality (raw to curated and rejected) | `docker compose run --rm --build quality` | [Quality](#quality-raw---curated--rejected) |
| Warehouse (curated to star schema) | `docker compose run --rm --build dw` | [Data warehouse](#data-warehouse-curated---star-schema) |
| Pipeline and cube | Airflow UI or `docker compose exec airflow airflow dags trigger marketplace_pipeline` | [Pipeline](#pipeline-airflow-and-olap-cube) |
| Security, backup, restore, retention | `docker compose run --rm --build backup`, `restore`, `retention` | [Security](#security) |
| Dashboard | http://localhost:3030 (provisioned by `metabase-init`) | [Dashboard](#dashboard-metabase) |
| Benchmarks and matrix | `docker compose run --rm --build bench` | [Benchmarks](#benchmarks-and-dbms-selection) |
| Clean-run test | `bash scripts/clean_run.sh` | [Clean-run test](#clean-run-test) |
| Technical report PDF | `docker compose run --rm --build report` | [Technical report](#technical-report) |

## Documentation map

| Document | Content |
|---|---|
| [`docs/report/informe-tecnico.pdf`](docs/report/informe-tecnico.pdf) (source: [`informe-tecnico.md`](docs/report/informe-tecnico.md)) | Technical report (Spanish) |
| [`docs/demo-script.md`](docs/demo-script.md) | Script of the demo video (Spanish, 10 minutes, both members) |
| [`docs/decisions.md`](docs/decisions.md) | Design decisions and deviations, D-01 to D-49 |
| [`docs/quality-rules.md`](docs/quality-rules.md) | The 11 quality rules, expected counts, how to add one |
| [`docs/dw-model.md`](docs/dw-model.md) | Star schema, grain, measures, cube, how to change the grain |
| [`docs/security.md`](docs/security.md) | Data classification (Ley 8968), roles, backup and restore, retention, limits |
| [`docs/decision-sheet.md`](docs/decision-sheet.md) | The three findings of the dashboard (Spanish) |
| [`docs/dbms-selection.md`](docs/dbms-selection.md), [`docs/benchmarks/`](docs/benchmarks/) | Weighted DBMS selection matrix and benchmark results |
| [`docs/clean-run/`](docs/clean-run/clean-run-2026-12-02.md) | Observed result of the clean-run test |

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `docker compose` fails with a pipe or daemon error (`open //./pipe/dockerDesktopLinuxEngine`, `Cannot connect to the Docker daemon`) | Docker is not running. Start Docker Desktop and wait until `docker info` succeeds (D-04). |
| `Bind for 0.0.0.0:5432 failed` (another PostgreSQL, often a container of another project) | Set `POSTGRES_PORT=5433` in `.env`. Services inside Docker keep using 5432; only the host port changes. |
| `Bind for 0.0.0.0:3000 failed` or another port is busy | Metabase is already published on **3030** because 3000 is often taken (D-03). Change it with `METABASE_PORT` in `.env`; for the other ports see [Host port map](#host-port-map) and record the change in `docs/decisions.md`. |
| On Windows Git Bash a command with a container path fails with `No such file or directory` (for example `pytest -c metabase/pytest.ini ...` or `python -m pytest -q /opt/airflow/dags/tests`) | Git Bash rewrites paths that start with `/`. Prefix the command with `MSYS_NO_PATHCONV=1`. |
| `airflow dags test marketplace_pipeline 2026-11-01` fails after the first task | The date becomes the run start and the 1 h `dagrun_timeout` expires. Run `airflow dags test marketplace_pipeline` **without a date**, or trigger the DAG. |
| The first run of the DAG after `up` fails or validates fewer events | It ran before NiFi wrote the raw data or while it was still ingesting the Kafka backfill. `run_quality` retries; wait about 3 minutes and trigger the DAG again. |
| Metabase cards show "relation does not exist" and the filters are empty | The warehouse and the cube do not exist yet. Run the DAG, or `quality`, `dw` and `docker compose exec airflow python -m dw.run cube`. |
| After changing the definition of a materialized view nothing changes | `cube.sql` uses `IF NOT EXISTS` (D-27): `DROP MATERIALIZED VIEW dw.mv_despachos_mes` first, then `python -m dw.run cube`. |
| A new DAG file does not appear in Airflow | The scheduler looks every 5 minutes; `docker compose exec airflow airflow dags reserialize` makes it immediate. |
| NiFi shows no data after `down -v` and `up` | Normal for the first minute: `nifi-init` deploys the flow about 7 s after NiFi is healthy and the first objects appear shortly after. |
| The stack is slow or services are restarted | Docker has too little memory. Give it 6 GB or more (see Prerequisites). |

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
| 5432 | 5432 | PostgreSQL | default (`POSTGRES_PORT`) |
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

The group seed is `417230865`, the sum of the two team members' student IDs (`generators/config.py`; override with the `SEED` variable). The same seed always produces the same data. The reference date is fixed to 2026-11-30 and the activity window is the 90 days before it.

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

## Clean-run test

`scripts/clean_run.sh` is the from-scratch check of the whole platform (D-49). It runs `docker compose down -v` (**deleting the volumes of this project**), `up -d --build`, waits for every service and one-shot job, for the first raw objects and for NiFi to consume the Kafka backfill, triggers `marketplace_pipeline` and waits for it, validates the warehouse and the cube, checks Metabase, and runs the eight test suites, timing each phase. It ends with the stack up and loaded.

```bash
bash scripts/clean_run.sh                                  # about 6 min with the images already built
CLEAN_RUN_SKIP_TESTS=1 bash scripts/clean_run.sh           # rebuild, pipeline and checks only
CLEAN_RUN_HOST="my laptop" bash scripts/clean_run.sh       # label of the machine in the summary
bash scripts/tests/test_clean_run_lib.sh                   # tests of the script's helpers (plain bash, no Docker)
```

The summary table goes to `docs/clean-run/clean-run-<date>.md` (committed; the observed run is [`clean-run-2026-12-02.md`](docs/clean-run/clean-run-2026-12-02.md): 17 phases, all passed, 6 min 18 s) and the full output to `docs/clean-run/clean-run-<date>.log` (git-ignored). Exit status: 0 all passed, 1 a phase failed, 2 a phase the rest depends on failed. The suites it runs: generators 74, lake 67, quality 64, dw 61, Airflow DAG 13, security 58, Metabase 59 and bench 91 tests.

## Technical report

The technical report (Spanish, course language) is [`docs/report/informe-tecnico.pdf`](docs/report/informe-tecnico.pdf), built from [`docs/report/informe-tecnico.md`](docs/report/informe-tecnico.md) and the SVG diagrams in `docs/report/img/` (D-48). It covers the case, the architecture with a diagram, design decisions, quality rules and results, the dimensional model, the DBMS selection matrix, security and Ley N.º 8968, backup and restore, the dashboard and its three findings, the clean-run times, limitations and the team.

The PDF is built inside Docker (pandoc and WeasyPrint); nothing has to be installed on the host:

```bash
docker compose run --rm --build report                     # writes docs/report/informe-tecnico.pdf (about 15 pages)
bash scripts/tests/test_report_source.sh                   # checks that the source has every section required by the course
```

The Ley N.º 8968 article numbers quoted in the report and in `docs/security.md` come from memory of the public text and must be checked against the official text before delivery.

## Demo video

The script for the recording (10 minutes, both team members, commands and URLs per segment) is [`docs/demo-script.md`](docs/demo-script.md). The recording itself is made by the team and is not part of the repository.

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
docs/                  design decisions log, security and data classification (security.md), models, decision sheet (decision-sheet.md), DBMS selection matrix (dbms-selection.md), benchmark results (benchmarks/), demo script, clean-run summaries (clean-run/)
docs/report/           technical report source (informe-tecnico.md), diagrams (img/), PDF build files (profile `report`) and the PDF
scripts/               clean_run.sh (from-scratch check), lib/ (tested helpers) and tests/ (plain bash tests: helpers and report source)
```
