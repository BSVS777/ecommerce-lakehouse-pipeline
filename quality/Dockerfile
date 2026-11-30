# Quality stage (raw -> curated / rejected) and its tests.
# The code is also mounted at /app/quality by docker-compose, so edits (for
# example a new rule) take effect without rebuilding the image.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY . /app/quality

CMD ["python", "-m", "quality.run"]
