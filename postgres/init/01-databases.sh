#!/bin/bash
# Creates the logical databases and their owner users on the single PostgreSQL
# instance. Runs once, on first start of an empty data volume.
# Passwords come from the container environment (see .env.example).
set -eu

create_database() {
  local db_user="$1" db_password="$2" db_name="$3"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
CREATE ROLE ${db_user} WITH LOGIN PASSWORD '${db_password}';
CREATE DATABASE ${db_name} OWNER ${db_user};
SQL
}

# marketplace: OLTP source system. dw: star schema. airflow / metabase: app metadata.
create_database "${MARKETPLACE_DB_USER}" "${MARKETPLACE_DB_PASSWORD}" marketplace
create_database "${DW_DB_USER}"          "${DW_DB_PASSWORD}"          dw
create_database "${AIRFLOW_DB_USER}"     "${AIRFLOW_DB_PASSWORD}"     airflow
create_database "${METABASE_DB_USER}"    "${METABASE_DB_PASSWORD}"    metabase
