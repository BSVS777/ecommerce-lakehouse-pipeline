#!/usr/bin/env bash
# Clean-run test (T10.1): rebuild the whole platform from nothing, run the pipeline, check the
# warehouse and the dashboard, run every test suite, time each phase and write a summary.
#
#   bash scripts/clean_run.sh
#
# WARNING: `docker compose down -v` deletes every volume of this project (databases, MinIO, NiFi state).
# The script ends with the stack up and loaded, so it can be used as it is.
#
# Output (the date is the run day, YYYY-MM-DD):
#   docs/clean-run/clean-run-<date>.md   summary table (commit this one)
#   docs/clean-run/clean-run-<date>.log  full output of every phase (git-ignored)
#
# Environment: CLEAN_RUN_HOST (label of the machine in the summary), METABASE_PORT (default 3030),
# CLEAN_RUN_SKIP_TESTS=1 (only rebuild, run the pipeline and check; no test suites).
# Exit status: 0 when every phase passed, 1 when a phase failed, 2 when a phase the rest depends on failed.
set -u
export MSYS_NO_PATHCONV=1   # Git Bash on Windows must not rewrite container paths such as /opt/airflow

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 2
# shellcheck source=lib/clean_run_lib.sh
. "$ROOT/scripts/lib/clean_run_lib.sh"

DAY="$(date +%F)"
OUT_DIR="$ROOT/docs/clean-run"
SUMMARY="$OUT_DIR/clean-run-$DAY.md"
LOG="$OUT_DIR/clean-run-$DAY.log"
PHASES="$(mktemp)"
CAPTURE="$(mktemp)"
MB_PORT="${METABASE_PORT:-3030}"
HOST_LABEL="${CLEAN_RUN_HOST:-$(uname -srm)}"
mkdir -p "$OUT_DIR"
: > "$LOG"

say() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" | tee -a "$LOG"; }

# --- detail parsers: read the captured output of a phase on stdin ------------
detail_last_line() { result_line; }
detail_pytest() { pytest_result; }

# run_phase NAME PARSER CMD...: times CMD, appends its output to the log, records the result.
# Sets LAST_STATUS to ok or FAIL.
run_phase() {
  local name=$1 parser=$2 start rc detail
  shift 2
  say "phase $name: $*"
  start=$(date +%s)
  { printf '\n===== %s: %s =====\n' "$name" "$*"; "$@" 2>&1; } > "$CAPTURE"
  rc=$?
  cat "$CAPTURE" >> "$LOG"
  detail="$("$parser" < "$CAPTURE")"
  if [ "$rc" -eq 0 ]; then LAST_STATUS=ok; else LAST_STATUS=FAIL; detail="exit $rc; $detail"; fi
  phase_record "$PHASES" "$name" "$LAST_STATUS" "$(($(date +%s) - start))" "$detail"
  say "phase $name: $LAST_STATUS ($(fmt_duration "$(($(date +%s) - start))")) $detail"
  [ "$rc" -eq 0 ]
}

finish() {
  local code=$1
  render_summary "$PHASES" "$DAY" "$HOST_LABEL" > "$SUMMARY"
  say "summary written to $SUMMARY"
  cat "$SUMMARY"
  rm -f "$PHASES" "$CAPTURE"
  exit "$code"
}

# fatal NAME PARSER CMD...: a failing phase stops the run (nothing after it would mean anything).
fatal() { run_phase "$@" || { say "stopping: $1 failed"; finish 2; }; }

# --- checks used by the phases ------------------------------------------------
service_ok() { # healthy service
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null)" = "healthy" ]
}
oneshot_ok() { # one-shot that exited with status 0
  [ "$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$1" 2>/dev/null)" = "exited 0" ]
}

wait_services() {
  local s
  for s in postgres mongo kafka minio nifi airflow metabase; do
    wait_until 600 5 service_ok "$s" || { echo "not healthy: $s"; docker compose ps; return 1; }
    echo "healthy: $s"
  done
  for s in kafka-init minio-init generators nifi-init security-init metabase-init; do
    wait_until 600 5 oneshot_ok "$s" || { echo "one-shot did not finish OK: $s"; docker logs --tail 40 "$s" 2>&1; return 1; }
    echo "completed: $s"
  done
  docker compose ps
  echo "RESULT: 7 services healthy, 6 one-shot jobs finished with exit 0"
}

do_teardown() {
  docker compose down -v --remove-orphans || return 1
  echo "RESULT: containers, network and volumes removed"
}

do_up() {
  docker compose up -d --build || return 1
  echo "RESULT: up returned with $(docker compose ps -q | wc -l | tr -d ' ') containers running"
}

raw_objects() { # raw/<source>/<entity> object count, read from the MinIO container
  docker exec minio sh -c "mc alias set local http://localhost:9000 \"\$MINIO_ROOT_USER\" \"\$MINIO_ROOT_PASSWORD\" >/dev/null && mc ls --recursive local/datalake/raw/$1 | wc -l" 2> /dev/null | tr -d ' \r'
}
has_raw() { local n; n="$(raw_objects "$1")"; [ -n "$n" ] && [ "$n" -gt 0 ]; }

wait_raw() {
  local p
  for p in postgres/pedidos postgres/detalle_pedido mongo/catalogo mongo/resenas csv/envios kafka/clickstream; do
    wait_until 900 10 has_raw "$p" || { echo "no raw objects under raw/$p after 15 min"; return 1; }
    echo "raw/$p: $(raw_objects "$p") objects"
  done
  echo "RESULT: first raw objects of every source after the start, $(raw_objects '') objects in raw/"
}

kafka_lag() {
  docker exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group nifi-raw 2> /dev/null | tr -d '\r' | kafka_lag_total
}
lag_small() { local l; l="$(kafka_lag)"; [ "$l" != "unknown" ] && [ "$l" -lt 1000 ]; }

# The 90-day clickstream backfill (about 115,000 events) is consumed by NiFi in the first minutes. The pipeline
# must not start before that, or it validates a half-loaded lake. Live events add about 2 per second, so the lag
# never reaches exactly 0; under 1000 means the backfill is done, and one more minute lets MergeRecord flush.
wait_nifi_caught_up() {
  wait_until 900 10 lag_small || { echo "NiFi consumer lag still $(kafka_lag) after 15 min"; return 1; }
  echo "consumer lag $(kafka_lag), waiting 70 s for the last micro-batch"
  sleep 70
  echo "RESULT: consumer lag $(kafka_lag), $(raw_objects kafka/clickstream) clickstream objects and $(raw_objects '') objects in raw/"
}

dag_listed() { docker compose exec -T airflow airflow dags list 2> /dev/null | grep -q marketplace_pipeline; }
dag_state() { docker compose exec -T airflow airflow dags list-runs -d marketplace_pipeline 2> /dev/null | tr -d '\r' | parse_run_state "$1"; }
dag_done() { case "$(dag_state "$1")" in success | failed) return 0 ;; *) return 1 ;; esac; }

run_dag() {
  local run_id="clean_run_$(date +%Y%m%dT%H%M%S)"
  wait_until 300 5 dag_listed || { echo "DAG marketplace_pipeline is not listed"; return 1; }
  docker compose exec -T airflow airflow dags unpause marketplace_pipeline > /dev/null 2>&1
  docker compose exec -T airflow airflow dags trigger marketplace_pipeline --run-id "$run_id" || return 1
  wait_until 1200 10 dag_done "$run_id" || { echo "DAG run $run_id did not finish in 20 min"; return 1; }
  local tasks
  tasks="$(docker compose exec -T airflow airflow tasks states-for-dag-run marketplace_pipeline "$run_id" 2>&1)"
  printf '%s\n' "$tasks" | tail -n 12
  [ "$(dag_state "$run_id")" = "success" ] || return 1
  echo "RESULT: run $run_id success, $(printf '%s\n' "$tasks" | grep -c '| success ') of 5 tasks success"
}

warehouse_check() {
  docker compose run -T --rm --build dw python -m dw.run validate || return 1
  local q counts
  q="select (select count(*) from dw.fact_actividad_producto) || ' ' || (select count(*) from dw.fact_despachos) || ' ' || (select count(*) from dw.v_cubo_ventas_rollup) || ' ' || (select count(*) from dw.mv_despachos_mes)"
  counts="$(docker compose exec -T -e PGPASSWORD=bi_lector_dev postgres psql -h 127.0.0.1 -U bi_lector -d dw -At -c "$q" | tr -d '\r')"
  [ -n "$counts" ] || return 1
  set -- $counts
  echo "RESULT: validate ok (as bi_lector): fact_actividad_producto $1 rows, fact_despachos $2, v_cubo_ventas_rollup $3, mv_despachos_mes $4"
}

metabase_check() {
  local health
  health="$(curl -s --max-time 20 "http://localhost:$MB_PORT/api/health")"
  echo "metabase health: $health"
  case "$health" in *'"ok"'*) ;; *) return 1 ;; esac
  docker compose run -T --rm metabase-export --check || return 1
  echo "RESULT: health ok on port $MB_PORT, dashboard export matches the committed one"
}

final_state() {
  docker compose ps --format '{{.Service}} {{.State}} {{.Status}}'
  local bad
  bad="$(docker compose ps --format '{{.Service}} {{.Status}}' | grep -ciE 'unhealthy|restarting|exited' || true)"
  [ "$bad" = "0" ] || return 1
  echo "RESULT: $(docker compose ps -q | wc -l | tr -d ' ') containers up, none unhealthy, restarting or exited"
}

# --- the run ------------------------------------------------------------------
say "clean run $DAY on: $HOST_LABEL"
say "docker: $(docker version --format '{{.Server.Version}}' 2> /dev/null), $(docker info --format '{{.NCPU}} CPUs, {{.MemTotal}} bytes of RAM' 2> /dev/null)"

fatal "teardown (down -v)" detail_last_line do_teardown
fatal "up -d --build" detail_last_line do_up
fatal "services healthy" detail_last_line wait_services
fatal "raw data in the lake (NiFi)" detail_last_line wait_raw
fatal "NiFi caught up with Kafka" detail_last_line wait_nifi_caught_up
run_phase "pipeline (DAG marketplace_pipeline)" detail_last_line run_dag
run_phase "warehouse validation and cube" detail_last_line warehouse_check
run_phase "metabase provisioning" detail_last_line metabase_check

if [ "${CLEAN_RUN_SKIP_TESTS:-0}" != "1" ]; then
  run_phase "tests: generators" detail_pytest docker compose run -T --rm generators pytest -q
  run_phase "tests: lake (NiFi + lake)" detail_pytest docker compose run -T --rm --build lake-tests
  run_phase "tests: quality" detail_pytest docker compose run -T --rm --build quality-tests
  run_phase "tests: dw" detail_pytest docker compose run -T --rm --build dw-tests
  run_phase "tests: airflow DAG" detail_pytest docker compose exec -T airflow python -m pytest -q /opt/airflow/dags/tests
  run_phase "tests: security" detail_pytest docker compose run -T --rm --build security-tests
  run_phase "tests: metabase" detail_pytest docker compose run -T --rm --build metabase-tests
  run_phase "tests: bench" detail_pytest docker compose run -T --rm --build bench-tests
fi

run_phase "final state (stack up)" detail_last_line final_state

if [ "$(failed_count "$PHASES")" -eq 0 ]; then finish 0; else finish 1; fi
