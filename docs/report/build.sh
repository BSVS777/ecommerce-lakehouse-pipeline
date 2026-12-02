#!/bin/sh
# Runs inside the report image with docs/report mounted at /work.
set -eu
cd /work

SRC="${REPORT_SRC:-informe-tecnico.md}"
OUT="${REPORT_PDF:-informe-tecnico.pdf}"
HTML="$(mktemp --suffix=.html)"

pandoc "$SRC" \
  --from markdown+pipe_tables+yaml_metadata_block \
  --to html5 --standalone --toc --toc-depth=2 \
  --css report.css \
  --resource-path=. \
  --output "$HTML"

weasyprint --base-url /work "$HTML" "$OUT"
rm -f "$HTML"
echo "PDF written: $OUT"
