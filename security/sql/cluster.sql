-- Cluster-level privileges. Applied by security/roles.py against the `postgres` database
-- after the roles exist. Idempotent: REVOKE then GRANT converges to the same state.

-- PostgreSQL lets every role connect to every database (CONNECT is granted to PUBLIC by default).
-- Close that door; each role gets CONNECT only where it works. Database owners (marketplace,
-- dw, airflow, metabase) connect to their own database as owners.
REVOKE ALL ON DATABASE marketplace, dw, airflow, metabase FROM PUBLIC;

REVOKE CONNECT ON DATABASE marketplace, dw, airflow, metabase FROM nifi_ingest, soporte, bi_lector, respaldo;

-- OLTP: the ingest role extracts, support reads masked views, the backup role dumps.
GRANT CONNECT ON DATABASE marketplace TO nifi_ingest, soporte, respaldo;
-- Warehouse: BI reads, the backup role dumps.
GRANT CONNECT ON DATABASE dw TO bi_lector, respaldo;

-- pg_dump needs to read every table and sequence; this built-in role is read-only.
GRANT pg_read_all_data TO respaldo;
