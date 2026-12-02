# Benchmark harness and DBMS selection matrix (docs/dbms-selection.md, decisions D-42 onward).
# One image runs the benchmark (`bench`), the matrix renderer and the tests (`bench-tests`).
# The code is also mounted at /app/bench by docker-compose, so edits need no rebuild.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY . /app/bench

CMD ["python", "-m", "bench.run"]
