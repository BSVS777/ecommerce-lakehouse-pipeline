# Metabase provisioning: one-shot `metabase-init` (admin user, `dw` connection as the read-only
# role `bi_lector`, questions and dashboard from the versioned definitions), the export command
# and the tests. The code is also mounted at /app/metabase by docker-compose, so editing a
# definition or a SQL file needs no rebuild.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY . /app/metabase

CMD ["python", "-m", "metabase.provision"]
