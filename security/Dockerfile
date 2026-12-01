# Security stage: least-privilege roles, backup/restore with SHA-256 checksums and
# the retention command. It needs the PostgreSQL 16 client tools (pg_dump,
# pg_restore must match the server major version) and the MongoDB database tools,
# so it starts from the postgres image and adds Python on top.
# The code is also mounted at /app/security by docker-compose, so edits take
# effect without rebuilding the image.
FROM postgres:16

# mongodump / mongorestore are static Go binaries: copy them from the mongo image
# instead of adding another apt repository.
COPY --from=mongo:7 /usr/bin/mongodump /usr/bin/mongorestore /usr/local/bin/

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY . /app/security

# The postgres image starts a server by default; this one only runs tools.
ENTRYPOINT []
CMD ["python", "-m", "security.roles"]
