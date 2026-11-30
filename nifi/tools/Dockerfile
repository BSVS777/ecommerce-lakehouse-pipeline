# Tooling around NiFi: one-shot flow deployment (`nifi_init.py`), the flow
# builder used to re-export the definition (`build_flow.py`) and the lake tests.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "nifi_init.py"]
