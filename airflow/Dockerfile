# Airflow 2.10 with the Python libraries the quality / load tasks need (and pytest for the DAG tests).
# Constraints keep pandas/pyarrow/boto3 compatible with this Airflow release.
FROM apache/airflow:2.10.5

# docker-compose mounts the `quality` and `dw` packages here; the scheduler and the
# task processes need it on the path (a shell started with `exec` already has it as cwd).
ENV PYTHONPATH=/opt/airflow

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    -c "https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt"

COPY --chmod=755 start.sh /opt/airflow/start.sh
