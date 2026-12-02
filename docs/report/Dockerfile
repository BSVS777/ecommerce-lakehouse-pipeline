# Builds the technical report PDF: Markdown -> HTML (pandoc) -> PDF (WeasyPrint).
# Nothing has to be installed on the host: `docker compose run --rm --build report` (see D-48).
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends pandoc libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir weasyprint==62.3 pydyf==0.10.0

WORKDIR /work
COPY build.sh /usr/local/bin/build-report
RUN chmod +x /usr/local/bin/build-report

# The report folder is mounted at /work (sources, images and the PDF written back).
CMD ["build-report"]
