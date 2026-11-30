# Data warehouse stage (curated -> PostgreSQL star schema) and its tests.
# The code is also mounted at /app/dw by docker-compose, so edits take effect
# without rebuilding the image. The curated zone is read with the helpers of
# the quality package, which compose mounts at /app/quality.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY . /app/dw

CMD ["python", "-m", "dw.run", "all"]
