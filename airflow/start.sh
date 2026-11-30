#!/bin/bash
# Single-container Airflow for a low-RAM demo: migrate the metadata DB, create
# the admin user, run the scheduler in the background and the webserver in the
# foreground (PID 1 child, so container logs and health follow the UI).
set -e

airflow db migrate

airflow users create \
  --role Admin \
  --username "${AIRFLOW_ADMIN_USER}" \
  --password "${AIRFLOW_ADMIN_PASSWORD}" \
  --firstname Admin --lastname User \
  --email admin@example.com || echo "Admin user already exists."

airflow scheduler &
exec airflow webserver
