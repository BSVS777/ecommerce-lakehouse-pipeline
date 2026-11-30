# ecommerce-lakehouse-pipeline

Data platform for the ISW-623 Advanced Databases final project (Group 12, case: e-commerce marketplace).

Pipeline: sources -> Apache NiFi -> MinIO data lake -> quality checks -> PostgreSQL star schema -> Airflow -> OLAP cube -> Metabase.

Status: environment (T1) and seeded data generators (T2) are in place; NiFi flows, quality, DW, DAG and dashboards follow.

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
| Metabase | http://localhost:3030 (container port 3000; change with `METABASE_PORT`) | created on first visit |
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

## Tests

Strict TDD with pytest, run inside the generators image (PostgreSQL and MongoDB integration tests run too because compose starts them):

```bash
docker compose run --rm generators pytest -q
```

## Layout

```
docker-compose.yml     whole environment
env.example            all credentials and tunables
postgres/init/         creates the four databases and owner users
generators/            seeded generators, loaders and Kafka producer (+ tests)
nifi/                  NiFi image with the PostgreSQL JDBC driver
airflow/               Airflow image, DAGs in airflow/dags
quality/  dw/          mounted into Airflow (filled in later tasks)
data/csv/              generated CSV sources
docs/                  design decisions log (and later the report)
```
