#!/usr/bin/env bash
# Checks that the technical report source has every section the course requires, its diagrams,
# the team and the build files. No Docker needed.
#   bash scripts/tests/test_report_source.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPORT_DIR="$HERE/../../docs/report"
SRC="$REPORT_DIR/informe-tecnico.md"

failures=0
checks=0

check() { # name condition-exit-status
  checks=$((checks + 1))
  if [ "$2" -eq 0 ]; then
    printf 'ok   %s\n' "$1"
  else
    failures=$((failures + 1))
    printf 'FAIL %s\n' "$1"
  fi
}

if [ ! -f "$SRC" ]; then
  echo "FAIL missing $SRC"
  exit 1
fi

has_heading() { grep -Eiq "^#{1,3} +([0-9]+\.? +)?$1" "$SRC"; }

# Sections required by the course (heading text, accents kept)
for h in \
  "Caso de estudio" \
  "Arquitectura" \
  "Decisiones de diseño" \
  "Reglas de calidad" \
  "Modelo dimensional" \
  "Matriz de selección de SGBD" \
  "Seguridad y normativa" \
  "Respaldo y restauración" \
  "Dashboard" \
  "Hallazgos" \
  "Prueba de ejecución limpia" \
  "Limitaciones" \
  "Equipo" ; do
  has_heading "$h"
  check "heading: $h" $?
done

# Every image the source mentions exists
for img in $(grep -oE '\]\(img/[^)]+\)' "$SRC" | sed -e 's/^](//' -e 's/)$//' | sort -u); do
  [ -f "$REPORT_DIR/$img" ]
  check "image exists: $img" $?
done
grep -q 'img/arquitectura.svg' "$SRC"
check "architecture diagram is referenced" $?

# Facts that must be in the report
grep -q 'Josué David Solís Gamboa' "$SRC"; check "team: Josué" $?
grep -q 'Bernal Santiago Vargas Solís' "$SRC"; check "team: Bernal" $?
grep -q 'ISW-623' "$SRC"; check "course" $?
grep -Eq '4[.,]35' "$SRC"; check "matrix: PostgreSQL JSONB 4.35" $?
grep -Eq '4[.,]00' "$SRC"; check "matrix: MongoDB 4.00" $?
grep -q 'D-47' "$SRC"; check "matrix: D-47 cited" $?
grep -q '8968' "$SRC"; check "Ley 8968" $?
grep -qi 'texto oficial' "$SRC"; check "article numbers to be checked against the official text" $?

# No tool or assistant attribution in the report
! grep -Eiq 'claude|anthropic|co-authored|chatgpt|copilot' "$SRC"
check "no assistant attribution" $?

# Build files
for f in Dockerfile build.sh report.css; do
  [ -f "$REPORT_DIR/$f" ]
  check "build file: $f" $?
done

printf '\n%d checks, %d failed\n' "$checks" "$failures"
[ "$failures" -eq 0 ]
