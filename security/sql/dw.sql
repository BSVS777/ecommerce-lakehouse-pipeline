-- Privileges of the warehouse database `dw`. Applied by security/roles.py as the administrator.
-- The role `dw` stays the owner and ETL user; `bi_lector` (Metabase) can only read.
-- Idempotent: starts from a clean slate for the managed roles.

-- The schema may not exist yet on a fresh stack (the dw stage creates it with the same IF NOT EXISTS).
CREATE SCHEMA IF NOT EXISTS dw AUTHORIZATION dw;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA dw FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA dw FROM nifi_ingest, soporte, bi_lector, respaldo;

-- bi_lector: read every dimension, fact, view and the materialized view of the schema dw
-- (none of them holds personal data, D-21). Nothing in `public`.
GRANT USAGE ON SCHEMA dw TO bi_lector;
GRANT SELECT ON ALL TABLES IN SCHEMA dw TO bi_lector;

-- Objects the ETL creates later (a new view, a rebuilt table) are readable without a new grant.
ALTER DEFAULT PRIVILEGES FOR ROLE dw IN SCHEMA dw GRANT SELECT ON TABLES TO bi_lector;
