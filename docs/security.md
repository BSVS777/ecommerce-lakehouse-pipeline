# Security, privacy and Ley N.º 8968

How the platform protects personal data and how that is demonstrated. Design decisions: D-30 to D-35 in [`decisions.md`](decisions.md). Code: `security/` (roles, backup, restore, retention), `quality/pseudonym.py`, `postgres/` and `nifi/tools/nifi_init.py`.

The platform is a student project that runs on generated, synthetic data. The controls below are the ones a real deployment would need; where this project stops short of that, the section "Limits" says so.

## 1. Summary of controls

| Requirement | Control | Where | Proof |
|---|---|---|---|
| Least-privilege roles | 4 PostgreSQL roles + 1 MongoDB user, none superuser or owner, `PUBLIC` privileges revoked | `security/roles.py`, `security/sql/*.sql`, service `security-init` | `security/tests/test_roles_integration.py` connects as each role and expects `permission denied` |
| Masked views | `seguridad.v_compradores_enmascarado`, `seguridad.v_pedidos_soporte` for the role `soporte`, which has no access to the base table | `security/sql/marketplace.sql` | same tests; malformed emails are masked too |
| Pseudonymization | keyed HMAC-SHA256 of the buyer id; name, email and address never reach curated | `quality/pseudonym.py` | `quality/tests/test_pseudonym.py` (curated and rejected objects contain no email or address) |
| Data minimisation | no buyer data in the warehouse (D-21) | `docs/dw-model.md` | `dw` test fails if `correo`, `direccion` or `comprador_id` appear |
| Backup and restore with checksum | `pg_dump` + `mongodump` to MinIO, SHA-256 manifest, verified before restoring, counts compared after | `security/backup.py`, `security/restore.py` | `test_backup_integration.py`, including a tampered dump |
| Retention | periods per zone, enforced by a command (dry run by default) | `security/retention.py` | `test_retention.py` |
| Card data | never stored: `pagos` holds method, status and amount only | `generators/schema.sql` | by construction (no column exists) |

## 2. Data classification (Ley N.º 8968)

The law (Ley de Protección de la Persona frente al tratamiento de sus datos personales, N.º 8968) classifies personal data in three groups, defined in its article 3 and treated in its article 9: **acceso irrestricto** (data in public databases of general access), **acceso restringido** (personal data that is not public: it may only be used for the purpose it was collected for) and **sensibles** (data revealing, for example, racial origin, political or religious convictions, health or sexual life; their processing is prohibited as a rule). Article 2 sets the scope: personal data held in automated or manual databases of public or private organisations. Article numbers are quoted from memory of the public text; check them against the official text before the report is submitted.

Project levels used below, from the least to the most protected:

| Level | Meaning | Ley 8968 group |
|---|---|---|
| Public | listed to anyone (catalogue) | not personal, or acceso irrestricto |
| Internal | business data, no person involved | not personal |
| Confidential | commercial data that must not leave the company | not personal (trade secret) |
| Personal | identifies or can identify a buyer or seller | **acceso restringido** |
| Sensitive | special categories of the law | **sensibles**: none are collected (see below) |

### Field by field

| Source | Entity.field | Level | Control |
|---|---|---|---|
| PostgreSQL `marketplace` | `categorias.id, nombre` | Public | readable by every role that needs the catalogue |
| | `vendedores.nombre` | Internal (business name) | not in the warehouse key; `dim_vendedor` keeps it for reports |
| | `vendedores.correo` | **Personal** | never loaded to the warehouse (D-21); `soporte` has no access |
| | `vendedores.provincia` | Internal | coarse geography |
| | `compradores.id` | **Personal** (identifier) | pseudonymized in curated |
| | `compradores.nombre` | **Personal** | masked for support (`C*** U***`); dropped in curated |
| | `compradores.correo` | **Personal** | masked for support (`c***@example.com`); dropped in curated |
| | `compradores.direccion` | **Personal** | support sees only the province; dropped in curated |
| | `compradores.provincia` | Internal (coarse) | kept: one of 7 provinces is not identifying |
| | `productos.*` | Public (listing) / Internal (`activo`) | no restriction |
| | `pedidos.comprador_id` | **Personal** (links a purchase to a buyer) | pseudonymized in curated; the support view keeps the internal id to look an order up |
| | `pedidos.monto, estado, canal, fecha_pedido, vendedor_id` | Confidential | read by ETL; aggregated in the warehouse |
| | `detalle_pedido.*` | Confidential | same |
| | `pagos.metodo, estado, monto` | Confidential | no card number, holder, CVV or token is stored: **never captured** |
| MongoDB `marketplace` | `catalogo.*` | Public | catalogue of products |
| | `resenas.comprador_id` | **Personal** | pseudonymized in curated |
| | `resenas.texto` | **Personal** if the buyer writes about themselves (free text) | kept in curated for analysis; the generator produces neutral text; a real system would scan it |
| | `resenas.puntaje, fecha, producto_id` | Internal | |
| CSV | `envios.pedido_id, mensajeria_id, fechas, estado` | Internal | no recipient name or address in the file |
| | `mensajerias.*` | Internal | carrier names |
| Kafka `clickstream` | `comprador_id` | **Personal** | pseudonymized in curated |
| | `session_id` | **Personal** (online identifier) | kept in curated for funnel counting; not loaded to the warehouse |
| | `event_id, producto_id, canal, tipo, ts` | Internal | |
| Warehouse `dw` | all tables and views | Internal / Confidential | no personal data (D-21); read-only role `bi_lector` |

**Sensitive data (Ley 8968, article 9): none is collected.** No field reveals origin, beliefs, health or sexual life; the buyer form has name, email, address and province only. This is the main justification for treating the data as `acceso restringido` and not as sensible: the platform minimises what it asks for.

### Why these controls match the classification

* **Purpose and minimisation.** The business questions (funnel, products viewed but not sold, slow sellers) never need to know *who* a buyer is. So curated carries a pseudonym, not the identity, and the warehouse carries nothing (D-21, D-32). What is not copied cannot leak.
* **Security of the data (article 10).** Access is by role and by need: ingestion can read but not change the source, support sees masked values, analysts see the warehouse only, the backup role reads only. Privileges are a script in the repository, applied automatically and testable.
* **Quality and storage limitation.** Retention (section 5) bounds how long raw copies, which still contain the original buyer data, remain in the lake.
* **Pseudonymization is not anonymization.** With the key, a pseudonym can be recomputed from a known buyer id (needed to answer an access or deletion request), so curated is still personal data in the legal sense, but its risk is much lower than that of raw.

### Consent, purpose and data-subject rights (ARCO)

The marketplace is the data controller. The warehouse and this pipeline are internal processing for statistical analysis. What a real deployment needs and where the platform helps:

| Obligation (Ley 8968) | What the platform provides | What stays outside the platform |
|---|---|---|
| Informed consent and purpose (article 5) | purpose of every field is in the table above | the consent text at registration, collected by the shop front end |
| Access, rectification, suppression (article 7) | buyers exist in a single OLTP table; pseudonyms can be recomputed with the key to find a buyer's rows in curated; the masked view lets support confirm a record without seeing it in full | the request procedure and response deadlines |
| Quality of the data (article 6) | quality rules R01-R11, rejected zone with reasons | |
| Security and confidentiality (articles 10 and 11) | roles, masking, pseudonymization, backups with checksum | physical security, staff confidentiality agreements |
| Registration with the data-protection agency (PRODHAB) | | to be assessed by the organisation if the database is used commercially |

Deletion in practice: delete the buyer row in the OLTP, then rebuild (`quality` rebuilds curated from raw; raw copies expire by the retention policy). Raw is an append-only copy, so an immediate erasure would also need targeted deletion in `raw/`: a documented limit.

## 3. Roles (least privilege)

Created by `security-init` (`python -m security.roles`), idempotent, passwords from the environment (`env.example`).

| Role | Connects to | Can | Cannot |
|---|---|---|---|
| `marketplace` (owner, existing) | `marketplace` | owns the OLTP schema; used by the generators | |
| `dw` (owner, existing) | `dw` | ETL: DDL, loads, cube | |
| `nifi_ingest` | `marketplace` | `SELECT` the 7 tables NiFi extracts | write, create, reach `dw` |
| `soporte` | `marketplace` | `SELECT` the two views of schema `seguridad` | read `compradores` or any base table, write, reach `dw` |
| `bi_lector` | `dw` | `SELECT` every table and view of schema `dw` (tables created later too) | write, create, reach `marketplace` (Metabase will use it) |
| `respaldo` | `marketplace`, `dw` | read everything (`pg_read_all_data`) to run `pg_dump` | write, reach `airflow` or `metabase` databases |
| `mongo_lector` (MongoDB) | `marketplace` | `read` | write; no admin role |

`PUBLIC` loses `CONNECT` on all four databases and every privilege on the `public` schemas; a role created later gets nothing until it is granted something (a test creates one and checks that it cannot connect anywhere). NiFi runs with `nifi_ingest` and `mongo_lector` (D-31).

Demonstration:

```bash
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select * from seguridad.v_compradores_enmascarado limit 3"
docker compose exec -e PGPASSWORD=soporte_dev postgres psql -h 127.0.0.1 -U soporte -d marketplace -c "select correo from public.compradores limit 1"   # permission denied for schema public
docker compose exec -e PGPASSWORD=bi_lector_dev postgres psql -h 127.0.0.1 -U bi_lector -d dw -c "delete from dw.fact_despachos"                      # permission denied
```

## 4. Backup and restore

`docker compose run --rm backup` writes, under `s3://datalake/backups/fecha=YYYY-MM-DD/<backup_id>/`:

| Object | Content |
|---|---|
| `marketplace.dump`, `dw.dump` | `pg_dump --format=custom`, taken with the read-only role `respaldo` |
| `mongo-marketplace.archive.gz` | `mongodump --archive --gzip`, taken with `mongo_lector` |
| `manifest.json` (written last) | for each artifact: key, SHA-256, size in bytes, row or document count per table / collection; creation time; the roles used |

`docker compose run --rm restore [--backup-id ID]` (default: the latest backup that has a manifest):

1. downloads the artifacts and recomputes SHA-256 and size;
2. **any difference ends the command with status 2 before any database is touched** (`CHECKSUM MISMATCH`);
3. restores into scratch targets only: PostgreSQL `marketplace_restore` and `dw_restore`, MongoDB `marketplace_restore` (recreated on each run; the code refuses to drop a name that does not end in `_restore`);
4. counts rows and documents in the targets and compares with the manifest (status 1 on any difference).

Demonstration of the tamper case: `python -m security.tamper` flips one byte of the latest `dw.dump` (the original is kept as `dw.dump.orig`; `--undo` puts it back), then run `restore`: it prints the expected and actual digest and exits 2, and no scratch database is created or modified. Restoring over the live databases is a deliberate manual step (`pg_restore --clean` into `marketplace`) not automated here.

## 5. Retention policy

Enforced by `docker compose run --rm retention` (dry run) and `... retention --apply`. Age comes from the `fecha=YYYY-MM-DD` partition in the object key.

| Zone | Keep | Reason |
|---|---|---|
| `raw/` | 365 days | source copies, still hold the original buyer data; one year covers a business cycle and bounds exposure. The quality stage rebuilds curated from **all** raw (D-15), so older raw is lost to curated on the next rebuild |
| `rejected/` | 90 days | rejected rows with the reason, to fix the source; a quarter is enough to follow up |
| `reports/` | 180 days | quality and warehouse validation reports, audit trail of the runs |
| `backups/` | 30 days, **but always the latest complete backup** | copies; a monthly window. The latest backup is never deleted, even if old, so a restore is always possible |
| `curated/` | no age limit | derived data, pseudonymized, rebuilt from raw |

Undated objects (the reference tables of curated) are never touched. `--days raw=30` tries another period and `--today 2027-06-01` evaluates the policy at another date, which is how the defense can show a deletion without waiting a year.

## 6. Limits (honest list)

* **One MinIO root account** is used by every service and by the lake itself. The role model covers the databases; object-level access control in MinIO (per-service access keys and bucket policies) is the natural next step.
* **Passwords and the pseudonymization key** are development values with defaults in `docker-compose.yml` and `env.example`. A real deployment needs a secret manager, a key-rotation plan (rotating the key changes every pseudonym) and TLS between containers (traffic is plain text on the Docker network).
* **The raw zone is a faithful copy** and contains the original buyer data (that is what makes it replayable). It is classified Personal and bounded by retention; encrypting it at rest is not done.
* **Backups live in the same MinIO** as the lake. A copy to another host or provider is needed for real disaster recovery. The manifest is checksummed content, not signed: someone who can rewrite both an artifact and the manifest can pass verification.
* **A new table is not readable by any new role** until a grant is added to `security/sql/` (intentional), except tables the ETL creates in schema `dw`, which `bi_lector` reads through default privileges.
* **No audit log** of who read what (PostgreSQL `log_statement` / `pgaudit` would provide it).
