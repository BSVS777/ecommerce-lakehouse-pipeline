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
