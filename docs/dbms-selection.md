# DBMS selection: weighted decision matrix

Course requirement (ISW-623 final project): *a weighted decision matrix that justifies every engine of the project (PostgreSQL, MongoDB and the store used for events or cache) with the team's own measurements.*

This document answers it for five roles of the platform. Every figure below is read from [`benchmarks/results.json`](benchmarks/results.json) (the committed output of `docker compose run --rm bench`, see [`benchmarks/results.md`](benchmarks/results.md) for the full table with the environment); the matrix itself is data in [`benchmarks/matrix.yml`](benchmarks/matrix.yml). The tables between the markers in section 5 are generated from both files by `python -m bench.matrix --write`, and a test fails if they are out of date. Decisions D-42 to D-46 in [`decisions.md`](decisions.md) explain the choices behind the method.

## 1. Roles and alternatives

| Role | What it stores | Engine in the platform today | Alternatives compared |
|---|---|---|---|
| 1. OLTP | orders, lines, payments, sellers, buyers (7 related tables) | PostgreSQL 16 | MongoDB (measured), MySQL (not measured) |
| 2. Data warehouse | star schema, ROLLUP/CUBE cube, dashboard queries | PostgreSQL 16 | MongoDB (measured), ClickHouse and DuckDB (not measured) |
| 3. Catalog and reviews | products with category-specific attributes, free-form reviews | MongoDB 7 | PostgreSQL JSONB with GIN (measured), Elasticsearch (not measured) |
| 4. Event stream | clickstream events (page view, add to cart, checkout, purchase) | Apache Kafka (KRaft) | PostgreSQL table (measured), RabbitMQ and Redis Streams (not measured) |
| 5. Data lake storage | raw, curated, rejected, reports and backups as objects | MinIO (S3 API) | local filesystem (measured), HDFS (not measured) |

"Engine in the platform today" is what the platform runs. Section 5 computes the winner of each role from the weights and scores, and section 6 reports where the two differ: for the catalog (role 3) they do.

## 2. Criteria and weights

Seven criteria, scored 1 (poor) to 5 (excellent) for every option. The weights of each role sum to 100% and describe what this project needs (small data, a team of two, one laptop shared by NiFi, Airflow, Metabase and the databases), not what an engine could do at another scale. They are in `matrix.yml` and can be changed: the tables and the winner are recomputed.

| Criterion | What it asks |
|---|---|
| Fit to the data model | Does the engine's native model match the data of the role? |
| Measured performance | Our own medians for the workloads of the role (section 3). Unmeasured options get a score from documented characteristics and say "Not measured". |
| Consistency and transactions | Atomicity, isolation, constraints, delivery guarantees. |
| Query capability | SQL features used here (joins, ROLLUP, CUBE, window functions) or the access pattern of the role (replay, object reads). |
| Scalability | Headroom beyond this project's volume (a low weight on purpose). |
| Operations and ecosystem | Integration with NiFi, Airflow and Metabase, RAM, one more engine to run, back up and secure. |
| Cost and licensing | Licence and cost of ownership. |

Rules that keep the matrix honest (enforced by tests, D-45):

- **Performance scores are computed**, never typed: for each workload of the role the best median scores 5, up to 1.5x slower 4, up to 3x 3, up to 10x 2, worse 1; the score is the mean over the workloads, rounded half up.
- **Only measured engines cite measurements.** An option marked *(not measured)* has a performance justification that starts with "Not measured" and no cell of it contains a measured figure.
- **The declared winner must be the highest total**; a tie is an error. The sensitivity line under each table says which single weight, doubled, would change the winner.

## 3. What was measured

| Group | Workloads | Engines |
|---|---|---|
| PostgreSQL vs MongoDB | `bulk_insert_orders` (orders with lines), `point_lookup` (an order with its lines by key), `aggregation_category_month`, `catalog_attr_query` (category plus two attribute equalities), `update_single` | PostgreSQL, MongoDB |
| Events | `event_ingest` (events per second, same events in all three), `kafka_e2e_latency` (one message from `produce` to the consumer) | Kafka, PostgreSQL, MongoDB (ingest only) |
| Lake | `lake_put`, `lake_get` (Parquet objects, MB/s) | MinIO, local filesystem |

Method (D-43, D-44): the same seeded data (group seed 417230865) in every engine; the idiomatic model of each (normalized tables with JSONB and a GIN index in PostgreSQL, embedded lines and a native sub-document with a wildcard index in MongoDB); answers verified against a ground truth before a time is reported; default configuration, durability aligned (`synchronous_commit` on, MongoDB `w=1, j=true`, Kafka `acks=all`); a warm-up and then repeated runs, median and p95. Everything runs in isolated objects (database `bench`, topic `bench-events`, prefix `bench/`) that are removed afterwards.

## 4. Environment of the committed run

See the header of [`benchmarks/results.md`](benchmarks/results.md): host OS, CPUs and RAM visible to Docker, versions of PostgreSQL, MongoDB, Kafka and MinIO, sizes, seed and total duration.

## 5. Matrix (generated)

<!-- matrix:start -->
### Key measurements

- Bulk insert of 20,000 orders with their lines: MongoDB median 147 ms against PostgreSQL 342 ms.
- Lookup of one order with its lines: PostgreSQL median 0.222 ms (p95 0.276 ms), MongoDB 0.290 ms (p95 0.360 ms).
- Aggregation of amount by category and month: PostgreSQL median 13.3 ms, MongoDB 19.8 ms.
- Catalog query on variable attributes (both engines use an index): PostgreSQL JSONB with GIN median 0.286 ms, MongoDB median 0.843 ms.
- Single-record update: PostgreSQL median 1.13 ms, MongoDB 1.39 ms (p95 1.27 and 2.26 ms).
- Event ingestion: Kafka median 460,527 events/s, MongoDB 126,853, PostgreSQL 110,290; one Kafka message takes a median of 0.547 ms from produce to consume (p95 0.733 ms).
- Lake objects: MinIO put 157 MB/s and get 810 MB/s; local filesystem put 1,114 MB/s and get 39,727 MB/s.

### Selected engine per role

| Role | Selected | Weighted total | Runner-up | Total |
|---|---|---:|---|---:|
| Role 1 - OLTP transactional store (orders, order lines, payments, sellers, buyers) | **PostgreSQL 16** | 4.70 | MySQL 8 (not measured) | 4.25 |
| Role 2 - Data warehouse (star schema, OLAP cube, dashboard queries) | **PostgreSQL 16** | 4.70 | ClickHouse (not measured) | 3.95 |
| Role 3 - Flexible product catalog and reviews | **PostgreSQL 16 (JSONB + GIN)** | 4.35 | MongoDB 7 (native documents) | 4.00 |
| Role 4 - Event stream (clickstream) | **Apache Kafka 3.8 (KRaft)** | 4.65 | RabbitMQ (not measured) | 3.15 |
| Role 5 - Data lake object storage (raw, curated, rejected, reports, backups) | **MinIO (S3 API)** | 3.95 | HDFS (not measured) | 3.55 |

### Role 1 - OLTP transactional store (orders, order lines, payments, sellers, buyers)

Many small writes and key lookups with integrity (an order must never exist without its lines and payment), read by NiFi for incremental extraction and by support staff through masked views.

**Selected: PostgreSQL 16** with a weighted total of 4.70 out of 5.

| Criterion | Weight | PostgreSQL 16 | MongoDB 7 | MySQL 8 (not measured) |
|---|---:|---:|---:|---:|
| Fit to the data model | 20% | 5 | 3 | 5 |
| Measured performance | 20% | 4 | 4 | 4 |
| Consistency and transactions | 25% | 5 | 4 | 5 |
| Query capability | 10% | 5 | 3 | 4 |
| Scalability | 5% | 3 | 5 | 3 |
| Operations and ecosystem | 15% | 5 | 3 | 3 |
| Cost and licensing | 5% | 5 | 3 | 4 |
| **Weighted total (1-5)** | 100% | **4.70** | 3.55 | 4.25 |

Sensitivity: doubling the weight of any single criterion (renormalized to 100%) does not change the winner.

Justification of every score:

| Criterion | Option | Score | Why |
|---|---|---:|---|
| Fit to the data model | PostgreSQL 16 | 5 | Seven related tables with keys and constraints are the textbook relational case (docs/dw-model.md, D-06). |
| Fit to the data model | MongoDB 7 | 3 | An order with embedded lines fits a document, but payments, sellers and buyers are shared entities that need references. |
| Fit to the data model | MySQL 8 (not measured) | 5 | InnoDB tables with foreign keys fit the same relational model as PostgreSQL. |
| Measured performance | PostgreSQL 16 | 4 | Medians: bulk insert 342 ms, lookup of an order with its lines 0.222 ms (p95 0.276 ms), single update 1.13 ms. |
| Measured performance | MongoDB 7 | 4 | Medians: bulk insert 147 ms, lookup of an order with its lines 0.290 ms (p95 0.360 ms), single update 1.39 ms. |
| Measured performance | MySQL 8 (not measured) | 4 | Not measured: documented as comparable to PostgreSQL for small OLTP transactions; no benchmark was run in this project. |
| Consistency and transactions | PostgreSQL 16 | 5 | Full ACID with foreign keys, CHECK constraints and MVCC; roles and masked views already enforce least privilege (D-30, D-32). |
| Consistency and transactions | MongoDB 7 | 4 | Multi-document ACID transactions exist (replica set required) but there are no foreign keys or CHECK constraints in the engine. |
| Consistency and transactions | MySQL 8 (not measured) | 5 | InnoDB gives ACID transactions and foreign keys. |
| Query capability | PostgreSQL 16 | 5 | Joins, window functions and the same SQL used later by the warehouse; Metabase and Airflow speak it natively. |
| Query capability | MongoDB 7 | 3 | The aggregation pipeline covers filters and grouping; joins across collections ($lookup) are clumsier than SQL. |
| Query capability | MySQL 8 (not measured) | 4 | Solid SQL with window functions and CTEs since 8.0, fewer analytical features (WITH ROLLUP but no CUBE or GROUPING SETS, and no partial indexes). |
| Scalability | PostgreSQL 16 | 3 | Vertical scaling plus read replicas; sharding needs extra tooling, which is enough for the volume of this project. |
| Scalability | MongoDB 7 | 5 | Native sharding and replica sets are the main strength of the engine. |
| Scalability | MySQL 8 (not measured) | 3 | Replication and read replicas; sharding needs add-ons. |
| Operations and ecosystem | PostgreSQL 16 | 5 | Already running for four databases (D-06); NiFi QueryDatabaseTableRecord, Airflow and Metabase connect without extra drivers. |
| Operations and ecosystem | MongoDB 7 | 3 | A second engine to run, back up and secure (D-33); NiFi has GetMongo, Metabase's MongoDB support is more limited than its SQL support. |
| Operations and ecosystem | MySQL 8 (not measured) | 3 | Would be a second relational engine next to the PostgreSQL that the warehouse and Airflow already need (D-06); JDBC driver and users to add. |
| Cost and licensing | PostgreSQL 16 | 5 | PostgreSQL licence is permissive and free of charge. |
| Cost and licensing | MongoDB 7 | 3 | Free to use under the SSPL, which is not an OSI-approved licence. |
| Cost and licensing | MySQL 8 (not measured) | 4 | Community edition under GPL, owned by Oracle. |

### Role 2 - Data warehouse (star schema, OLAP cube, dashboard queries)

Aggregations over about 47,000 activity rows and 7,400 dispatches with ROLLUP, CUBE and a materialized view, loaded by Python and read by Metabase. Volume is small; features and integration matter more than raw speed.

**Selected: PostgreSQL 16** with a weighted total of 4.70 out of 5.

| Criterion | Weight | PostgreSQL 16 | MongoDB 7 | ClickHouse (not measured) | DuckDB (not measured) |
|---|---:|---:|---:|---:|---:|
| Fit to the data model | 20% | 4 | 2 | 5 | 4 |
| Measured performance | 20% | 5 | 4 | 4 | 4 |
| Consistency and transactions | 5% | 5 | 3 | 2 | 3 |
| Query capability | 25% | 5 | 2 | 4 | 5 |
| Scalability | 5% | 3 | 4 | 5 | 2 |
| Operations and ecosystem | 20% | 5 | 3 | 3 | 2 |
| Cost and licensing | 5% | 5 | 3 | 4 | 5 |
| **Weighted total (1-5)** | 100% | **4.70** | 2.80 | 3.95 | 3.75 |

Sensitivity: doubling the weight of any single criterion (renormalized to 100%) does not change the winner.

Justification of every score:

| Criterion | Option | Score | Why |
|---|---|---:|---|
| Fit to the data model | PostgreSQL 16 | 4 | A star schema with surrogate keys and an unknown member is native; row storage is not the ideal layout for analytics. |
| Fit to the data model | MongoDB 7 | 2 | Facts and dimensions with shared surrogate keys are relational; documents would duplicate dimension data in every fact. |
| Fit to the data model | ClickHouse (not measured) | 5 | A column store built for fact tables and wide aggregations. |
| Fit to the data model | DuckDB (not measured) | 4 | An embedded column store that reads Parquet straight from the lake. |
| Measured performance | PostgreSQL 16 | 5 | Aggregation of amount by category and month over 20,000 orders: median 13.3 ms (p95 13.8 ms). |
| Measured performance | MongoDB 7 | 4 | The same aggregation over embedded order lines: median 19.8 ms (p95 20.2 ms). |
| Measured performance | ClickHouse (not measured) | 4 | Not measured: documented as one to two orders of magnitude faster than row stores on large scans; at this project's 47,000 rows the gap would be small and was not tested. |
| Measured performance | DuckDB (not measured) | 4 | Not measured: documented as fast for analytics on a single machine; the volume here is too small to separate it from PostgreSQL without a test. |
| Consistency and transactions | PostgreSQL 16 | 5 | A load is one transaction (DELETE + COPY, D-23); a failed load leaves the previous content. |
| Consistency and transactions | MongoDB 7 | 3 | Multi-document transactions are possible but a bulk reload with an atomic swap needs extra care. |
| Consistency and transactions | ClickHouse (not measured) | 2 | No multi-statement ACID transactions, mutations are asynchronous; a reload must be designed around that. |
| Consistency and transactions | DuckDB (not measured) | 3 | ACID inside one process; only one writer process at a time. |
| Query capability | PostgreSQL 16 | 5 | ROLLUP, CUBE, GROUPING(), window functions and materialized views are used by the cube (D-27). |
| Query capability | MongoDB 7 | 2 | The aggregation pipeline has $group but no ROLLUP, CUBE or materialized view, so each cube level would be a separate pipeline. |
| Query capability | ClickHouse (not measured) | 4 | SQL with GROUP BY ROLLUP/CUBE and WITH TOTALS, though its dialect differs from PostgreSQL. |
| Query capability | DuckDB (not measured) | 5 | Very complete analytical SQL, including ROLLUP, CUBE and GROUPING SETS. |
| Scalability | PostgreSQL 16 | 3 | Single node; the 47,000 + 7,400 rows load in seconds, tens of millions would need partitioning. |
| Scalability | MongoDB 7 | 4 | Sharding scales aggregations out, which this volume does not need. |
| Scalability | ClickHouse (not measured) | 5 | Distributed tables and sharding are core features. |
| Scalability | DuckDB (not measured) | 2 | Single process on a single machine, no server mode for concurrent writers. |
| Operations and ecosystem | PostgreSQL 16 | 5 | Same engine as the source (D-06), Airflow loads it with psycopg2 and Metabase reads it as the read-only role bi_lector (D-38). |
| Operations and ecosystem | MongoDB 7 | 3 | Metabase's MongoDB support is more limited than its SQL support; no extra engine is needed since it already stores the catalog. |
| Operations and ecosystem | ClickHouse (not measured) | 3 | One more server and a Metabase driver that is installed as a separate plugin; Airflow needs a client library. |
| Operations and ecosystem | DuckDB (not measured) | 2 | An embedded library, not a server: Metabase would need a separately installed driver and the database file cannot be shared safely by several containers. |
| Cost and licensing | PostgreSQL 16 | 5 | Permissive licence, no cost. |
| Cost and licensing | MongoDB 7 | 3 | Free under the SSPL. |
| Cost and licensing | ClickHouse (not measured) | 4 | Open source (Apache 2.0). |
| Cost and licensing | DuckDB (not measured) | 5 | MIT licence. |

### Role 3 - Flexible product catalog and reviews

Products whose attributes differ by category (RAM for electronics, size for fashion) and free-form reviews, queried by category plus attribute values.

**Selected: PostgreSQL 16 (JSONB + GIN)** with a weighted total of 4.35 out of 5.

| Criterion | Weight | MongoDB 7 (native documents) | PostgreSQL 16 (JSONB + GIN) | Elasticsearch (not measured) |
|---|---:|---:|---:|---:|
| Fit to the data model | 30% | 5 | 4 | 4 |
| Measured performance | 20% | 3 | 5 | 4 |
| Consistency and transactions | 5% | 4 | 5 | 2 |
| Query capability | 15% | 4 | 4 | 5 |
| Scalability | 10% | 5 | 3 | 5 |
| Operations and ecosystem | 15% | 3 | 5 | 1 |
| Cost and licensing | 5% | 3 | 5 | 3 |
| **Weighted total (1-5)** | 100% | 4.00 | **4.35** | 3.65 |

Sensitivity: doubling the weight of any single criterion (renormalized to 100%) does not change the winner.

Justification of every score:

| Criterion | Option | Score | Why |
|---|---|---:|---|
| Fit to the data model | MongoDB 7 (native documents) | 5 | Each product is one document with the attributes of its category and no empty columns; reviews are documents of the same shape. |
| Fit to the data model | PostgreSQL 16 (JSONB + GIN) | 4 | A JSONB column holds variable attributes while keys stay relational; the shape is less natural and updates rewrite the whole value. |
| Fit to the data model | Elasticsearch (not measured) | 4 | Schemaless JSON documents with strong filtering on many attributes. |
| Measured performance | MongoDB 7 (native documents) | 3 | Category plus two attribute equalities over 5,000 products: median 0.843 ms (p95 1.01 ms). |
| Measured performance | PostgreSQL 16 (JSONB + GIN) | 5 | Same query with attrs @> filter and a GIN index over 5,000 products: median 0.286 ms (p95 0.346 ms). |
| Measured performance | Elasticsearch (not measured) | 4 | Not measured: documented as very fast for faceted search; no benchmark was run in this project. |
| Consistency and transactions | MongoDB 7 (native documents) | 4 | Single-document operations are atomic; cross-document transactions are possible but rarely needed for a catalog. |
| Consistency and transactions | PostgreSQL 16 (JSONB + GIN) | 5 | Full ACID, the catalog could be joined with orders in one transaction. |
| Consistency and transactions | Elasticsearch (not measured) | 2 | Near-real-time search index, not a system of record. |
| Query capability | MongoDB 7 (native documents) | 4 | Filters on nested attributes, wildcard indexes and the aggregation pipeline cover the queries asked. |
| Query capability | PostgreSQL 16 (JSONB + GIN) | 4 | JSONB operators and SQL/JSON paths work, but range queries on attributes cannot use the GIN index. |
| Query capability | Elasticsearch (not measured) | 5 | Full-text search, facets and aggregations are its purpose. |
| Scalability | MongoDB 7 (native documents) | 5 | Sharding and replica sets suit a catalog that grows in documents and variety. |
| Scalability | PostgreSQL 16 (JSONB + GIN) | 3 | Vertical scaling; no sharding without extra tools. |
| Scalability | Elasticsearch (not measured) | 5 | Sharded by design. |
| Operations and ecosystem | MongoDB 7 (native documents) | 3 | Already running as a source (T2); NiFi GetMongo extracts it and the quality stage consolidates versions (R08). |
| Operations and ecosystem | PostgreSQL 16 (JSONB + GIN) | 5 | No new engine to run, back up or secure. |
| Operations and ecosystem | Elasticsearch (not measured) | 1 | A JVM cluster that needs several GB of RAM, too heavy next to NiFi, Airflow and Metabase on a 6 GB laptop. |
| Cost and licensing | MongoDB 7 (native documents) | 3 | Free under the SSPL. |
| Cost and licensing | PostgreSQL 16 (JSONB + GIN) | 5 | Permissive licence, no cost. |
| Cost and licensing | Elasticsearch (not measured) | 3 | Source-available licensing (Elastic License / SSPL / AGPL options). |

### Role 4 - Event stream (clickstream)

Page views, add-to-cart, checkout and purchase events: a continuous stream that must be buffered, replayed and read by NiFi in micro-batches (D-12) without losing events on restart.

**Selected: Apache Kafka 3.8 (KRaft)** with a weighted total of 4.65 out of 5.

| Criterion | Weight | Apache Kafka 3.8 (KRaft) | RabbitMQ (not measured) | Redis Streams (not measured) | PostgreSQL 16 table |
|---|---:|---:|---:|---:|---:|
| Fit to the data model | 25% | 5 | 3 | 3 | 2 |
| Measured performance | 25% | 5 | 3 | 4 | 2 |
| Consistency and transactions | 10% | 4 | 4 | 2 | 5 |
| Query capability | 5% | 3 | 2 | 3 | 5 |
| Scalability | 15% | 5 | 3 | 3 | 2 |
| Operations and ecosystem | 15% | 4 | 3 | 3 | 5 |
| Cost and licensing | 5% | 5 | 5 | 3 | 5 |
| **Weighted total (1-5)** | 100% | **4.65** | 3.15 | 3.15 | 3.05 |

Sensitivity: doubling the weight of any single criterion (renormalized to 100%) does not change the winner.

Justification of every score:

| Criterion | Option | Score | Why |
|---|---|---:|---|
| Fit to the data model | Apache Kafka 3.8 (KRaft) | 5 | An append-only, replayable log with consumer offsets: exactly the clickstream shape and what lets NiFi resume after a restart. |
| Fit to the data model | RabbitMQ (not measured) | 3 | A message broker: messages leave the queue once acknowledged, so replaying the 90-day backfill is not natural (streams add this). |
| Fit to the data model | Redis Streams (not measured) | 3 | A log-like structure with consumer groups, but kept in memory so the 115,000-event backfill competes for RAM. |
| Fit to the data model | PostgreSQL 16 table | 2 | A table is not a log: consumers have to poll and track their own position, and a delete-and-vacuum cycle replaces retention. |
| Measured performance | Apache Kafka 3.8 (KRaft) | 5 | Ingest of 20,000 events (acks=all, one broker): median 460,527 events/s; produce-to-consume latency of one message: median 0.547 ms (p95 0.733 ms). |
| Measured performance | RabbitMQ (not measured) | 3 | Not measured: documented as lower throughput than a log-based system for large event volumes; no benchmark was run in this project. |
| Measured performance | Redis Streams (not measured) | 4 | Not measured: documented as very fast because it is in memory; no benchmark was run in this project. |
| Measured performance | PostgreSQL 16 table | 2 | Ingest of the same 20,000 events in batched inserts: median 110,290 events/s. |
| Consistency and transactions | Apache Kafka 3.8 (KRaft) | 4 | Order per partition and at-least-once delivery (D-12); exactly-once needs transactions that the flow does not use. |
| Consistency and transactions | RabbitMQ (not measured) | 4 | Acknowledgements, publisher confirms and durable queues. |
| Consistency and transactions | Redis Streams (not measured) | 2 | Asynchronous replication and configurable persistence can lose acknowledged events. |
| Consistency and transactions | PostgreSQL 16 table | 5 | Full ACID, the strongest guarantee of the options. |
| Query capability | Apache Kafka 3.8 (KRaft) | 3 | Consumption by offset and replay; no ad-hoc queries, which the lake and the warehouse provide later. |
| Query capability | RabbitMQ (not measured) | 2 | No replay or offset-based reading in classic queues. |
| Query capability | Redis Streams (not measured) | 3 | Range reads by id and consumer groups. |
| Query capability | PostgreSQL 16 table | 5 | Any SQL over the events once stored. |
| Scalability | Apache Kafka 3.8 (KRaft) | 5 | Partitions and brokers scale throughput horizontally. |
| Scalability | RabbitMQ (not measured) | 3 | Clustering and federation, but a classic queue lives on one node. |
| Scalability | Redis Streams (not measured) | 3 | Bounded by memory; Redis Cluster shards by key. |
| Scalability | PostgreSQL 16 table | 2 | A single writer node and a table that grows without partitioning. |
| Operations and ecosystem | Apache Kafka 3.8 (KRaft) | 4 | Single-node KRaft needs no Zookeeper and used about 0.36 GB of RAM in T1; NiFi ConsumeKafkaRecord is built in. |
| Operations and ecosystem | RabbitMQ (not measured) | 3 | Another service to add; NiFi has AMQP processors. |
| Operations and ecosystem | Redis Streams (not measured) | 3 | Another service and client library to add; used mostly as a cache, which is a different role. |
| Operations and ecosystem | PostgreSQL 16 table | 5 | No new engine. |
| Cost and licensing | Apache Kafka 3.8 (KRaft) | 5 | Apache 2.0 licence. |
| Cost and licensing | RabbitMQ (not measured) | 5 | Open source under MPL 2.0. |
| Cost and licensing | Redis Streams (not measured) | 3 | Licence terms changed in 2024 and 2025; forks such as Valkey exist. |
| Cost and licensing | PostgreSQL 16 table | 5 | Permissive licence, no cost. |

### Role 5 - Data lake object storage (raw, curated, rejected, reports, backups)

Immutable JSON Lines and Parquet objects under dated prefixes, written by NiFi (PutS3Object) and Python, read by the quality stage, the warehouse load and the backup and retention commands.

**Selected: MinIO (S3 API)** with a weighted total of 3.95 out of 5.

| Criterion | Weight | MinIO (S3 API) | Local filesystem | HDFS (not measured) |
|---|---:|---:|---:|---:|
| Fit to the data model | 25% | 5 | 3 | 4 |
| Measured performance | 15% | 2 | 5 | 4 |
| Consistency and transactions | 10% | 4 | 3 | 4 |
| Query capability | 10% | 4 | 3 | 4 |
| Scalability | 15% | 4 | 1 | 5 |
| Operations and ecosystem | 20% | 4 | 3 | 1 |
| Cost and licensing | 5% | 4 | 5 | 4 |
| **Weighted total (1-5)** | 100% | **3.95** | 3.10 | 3.55 |

Sensitivity: doubling the weight of any single criterion (renormalized to 100%) does not change the winner.

Justification of every score:

| Criterion | Option | Score | Why |
|---|---|---:|---|
| Fit to the data model | MinIO (S3 API) | 5 | Objects, prefixes and `fecha=` partitions are the S3 model that NiFi, boto3, pandas and pyarrow expect (D-08, D-16). |
| Fit to the data model | Local filesystem | 3 | Folders imitate prefixes, but there is no object API, versioning or metadata. |
| Fit to the data model | HDFS (not measured) | 4 | Large immutable files and Parquet are its design centre, but it is a file system, not an object API. |
| Measured performance | MinIO (S3 API) | 2 | Parquet objects of 5,790,450 bytes over the S3 API: put median 157 MB/s, get median 810 MB/s, far below the local filesystem because every object crosses HTTP and the Docker network. |
| Measured performance | Local filesystem | 5 | Same Parquet objects written with fsync and read back: put median 1,114 MB/s, get median 39,727 MB/s (reads served from the OS cache). |
| Measured performance | HDFS (not measured) | 4 | Not measured: documented as high sequential throughput on a cluster; a single-node install here would not show it. |
| Consistency and transactions | MinIO (S3 API) | 4 | Read-after-write consistency per object and checksums (ETag); no multi-object transactions, so replacing a prefix is written-then-deleted (D-15). |
| Consistency and transactions | Local filesystem | 3 | POSIX semantics inside one host; no versioning or checksums unless added. |
| Consistency and transactions | HDFS (not measured) | 4 | Single-writer files with strong consistency for committed data. |
| Query capability | MinIO (S3 API) | 4 | No query engine of its own, but Parquet is read directly by pandas, pyarrow and DuckDB-style engines. |
| Query capability | Local filesystem | 3 | Any tool can open a file, but only on that host. |
| Query capability | HDFS (not measured) | 4 | Read by every engine of the Hadoop ecosystem. |
| Scalability | MinIO (S3 API) | 4 | Distributed mode with erasure coding; this project runs one node. |
| Scalability | Local filesystem | 1 | Bounded by one disk and one machine; the containers would have to share a bind mount. |
| Scalability | HDFS (not measured) | 5 | Scales to thousands of nodes. |
| Operations and ecosystem | MinIO (S3 API) | 4 | PutS3Object is built into NiFi and boto3 works unchanged; the image is a frozen legacy build (D-02). |
| Operations and ecosystem | Local filesystem | 3 | No service to run, but every container needs the same mount and permissions. |
| Operations and ecosystem | HDFS (not measured) | 1 | NameNode, DataNode and a JVM stack: far too heavy for a 6 GB laptop shared with NiFi, Airflow and Metabase. |
| Cost and licensing | MinIO (S3 API) | 4 | Open source (AGPLv3); the community edition has fewer management features. |
| Cost and licensing | Local filesystem | 5 | No cost. |
| Cost and licensing | HDFS (not measured) | 4 | Apache 2.0 licence, but hardware and administration cost is high. |
<!-- matrix:end -->

## 6. Reading the results

The statements below describe the committed run (`benchmarks/results.md`); the figures are in the "Key measurements" list and in the justification of each score in section 5. They will move a little on every run, the ordering of the big gaps should not.

- **Role 1, OLTP: PostgreSQL.** It wins on consistency (foreign keys, constraints, ACID), SQL and on being the engine that already serves four databases (D-06). MongoDB inserts the same orders more than twice as fast because one order is one document (no second table), but PostgreSQL was faster in the lookup of an order with its lines, in the aggregation and in the single update. The only unmeasured alternative that comes close is MySQL, and it adds a second relational engine for no gain.
- **Role 2, warehouse: PostgreSQL.** It was the faster of the two measured engines on the category-by-month aggregation and it is the only option with `ROLLUP`, `CUBE` and materialized views all in the SQL that Airflow and Metabase already use. ClickHouse and DuckDB would likely be faster on much larger fact tables; that was not measured and at 47,000 rows it is not the constraint.
- **Role 3, catalog: the matrix selects PostgreSQL JSONB, not MongoDB.** With a GIN index PostgreSQL answered the category-plus-two-attributes query about three times faster than MongoDB with a wildcard index (both used their index, see `uses_index` in `results.json`), and it scores higher on consistency and operations because it needs no second engine. MongoDB wins on fit to the data model and on scalability. The result is stable: doubling any single weight does not change the winner. **This does not match the platform today**, which keeps the catalog and the reviews in MongoDB. The reasons to keep it are not in the matrix: the case works with heterogeneous sources and the course expects a document store among them, the catalog is the *source* that NiFi extracts (the platform is not choosing where the warehouse reads its catalog from), and the volume (5,000 documents in the benchmark, 500 in the project) is far too small for the speed difference to matter. The honest reading is: on engineering merit alone at this scale PostgreSQL JSONB is enough; MongoDB is kept because the project's source landscape needs a document store and it was already built and tested (T2-T4, D-11, D-15).
- **Role 4, events: Kafka.** It ingested the same events several times faster than PostgreSQL and MongoDB and delivered a message to a consumer in well under a millisecond at the median (the latency has a long tail: see p95 and max). The decisive factor is the model, not the speed: an append-only, replayable log with consumer offsets is what lets NiFi resume after a restart (D-12). The ingestion rate of a single producer has a wide spread between repetitions (min and max in `results.md`), so use the median, not one run. RabbitMQ and Redis Streams were not measured.
- **Role 5, lake: MinIO.** It is far slower than the local filesystem, which the matrix records (that comparison reads from the OS page cache and the filesystem has no object API, so it is a ceiling, not an alternative that can replace the S3 interface NiFi's `PutS3Object` needs). MinIO still wins because of fit (objects, prefixes, `fecha=` partitions), operations and scalability; HDFS would add a NameNode and a JVM stack to a 6 GB laptop.

What the numbers do not show: behaviour at millions of rows, concurrent users, failure recovery, or tuned configurations.

## 7. Limits

- One laptop, one Docker VM, one node of each engine, default configuration; the stack (NiFi, Airflow, Metabase, producer) runs at the same time, so absolute numbers are only comparable inside one run and change between runs.
- Small data. What differs at millions of rows (column stores, sharding, partitioning) is not measured; it only enters through documented characteristics and is labelled.
- The Docker bridge is not a real network; the local filesystem reads come from the OS page cache and the filesystem has no object API, so it is a reference, not an equivalent of an object store.
- The PostgreSQL and MongoDB data models are not identical by design; a different MongoDB model (normalized collections and `$lookup`) would give other numbers.
- Seven alternatives were not measured (MySQL, ClickHouse, DuckDB, Elasticsearch, RabbitMQ, Redis Streams, HDFS). Their scores come from documented characteristics, are labelled, and are the weakest part of the matrix.
- Scores are a judgment aid. The weights and the bands are explicit so a reader can disagree and recompute.

## 8. Reproduce

```bash
docker compose up -d
BENCH_HOST_OS="<your OS>" docker compose run --rm --build bench      # rewrites docs/benchmarks/results.{json,csv,md}
docker compose run --rm bench python -m bench.matrix --write         # re-render section 5
docker compose run --rm bench-tests                                  # tests
```
