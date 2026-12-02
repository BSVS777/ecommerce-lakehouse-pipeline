#!/usr/bin/env bash
# Tests of the helpers used by scripts/clean_run.sh (no Docker needed).
#   bash scripts/tests/test_clean_run_lib.sh
# Plain bash on purpose: the host may have no Python or pytest.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB="$HERE/../lib/clean_run_lib.sh"

failures=0
checks=0

assert_eq() { # name expected actual
  checks=$((checks + 1))
  if [ "$2" != "$3" ]; then
    failures=$((failures + 1))
    printf 'FAIL %s\n  expected: %s\n  actual:   %s\n' "$1" "$2" "$3"
  else
    printf 'ok   %s\n' "$1"
  fi
}

assert_contains() { # name needle haystack
  checks=$((checks + 1))
  case "$3" in
    *"$2"*) printf 'ok   %s\n' "$1" ;;
    *) failures=$((failures + 1)); printf 'FAIL %s\n  missing: %s\n  in: %s\n' "$1" "$2" "$3" ;;
  esac
}

if [ ! -f "$LIB" ]; then
  echo "FAIL missing $LIB"
  exit 1
fi
# shellcheck source=../lib/clean_run_lib.sh
. "$LIB"

# --- fmt_duration -----------------------------------------------------------
assert_eq "fmt_duration seconds only" "45s" "$(fmt_duration 45)"
assert_eq "fmt_duration minutes" "1m35s" "$(fmt_duration 95)"
assert_eq "fmt_duration exact minute" "2m00s" "$(fmt_duration 120)"
assert_eq "fmt_duration hours" "1h02m03s" "$(fmt_duration 3723)"
assert_eq "fmt_duration zero" "0s" "$(fmt_duration 0)"

# --- pytest_result ----------------------------------------------------------
assert_eq "pytest_result passed" "61 passed" \
  "$(printf '....\n61 passed in 15.5s\n' | pytest_result)"
assert_eq "pytest_result passed with deselected" "40 passed, 9 deselected" \
  "$(printf '40 passed, 9 deselected in 2.1s\n' | pytest_result)"
assert_eq "pytest_result failed" "2 failed, 59 passed" \
  "$(printf '2 failed, 59 passed in 9.0s\n' | pytest_result)"
assert_eq "pytest_result no summary" "no pytest summary" \
  "$(printf 'something else\n' | pytest_result)"
assert_eq "pytest_result strips ANSI and ====" "13 passed" \
  "$(printf '\033[32m======= 13 passed in 3.2s =======\033[0m\n' | pytest_result)"

# --- result_line -------------------------------------------------------------
assert_eq "result_line takes the RESULT line" "7 healthy" \
  "$(printf 'noise\nRESULT: 7 healthy\nmore noise\n\n' | result_line)"
assert_eq "result_line takes the last RESULT line" "second" \
  "$(printf 'RESULT: first\nRESULT: second\n' | result_line)"
assert_eq "result_line falls back to the last non-empty line" "last line" \
  "$(printf 'one\nlast line\n\n' | result_line)"
assert_eq "result_line truncates long fallback lines" "$(printf 'x%.0s' $(seq 1 110))" \
  "$(printf 'x%.0s' $(seq 1 200) | result_line)"
assert_eq "result_line on empty input" "" "$(printf '' | result_line)"

# --- phase log + summary ----------------------------------------------------
tmp="$(mktemp)"
phase_record "$tmp" "teardown" "ok" 12 "down -v"
phase_record "$tmp" "up" "ok" 95 "all healthy"
phase_record "$tmp" "dw-tests" "FAIL" 20 "2 failed, 59 passed"

assert_eq "phase_record writes three lines" "3" "$(wc -l < "$tmp" | tr -d ' ')"
assert_eq "total_seconds adds every phase" "127" "$(total_seconds "$tmp")"
assert_eq "failed_count counts FAIL" "1" "$(failed_count "$tmp")"

out="$(render_summary "$tmp" "2026-12-02" "Windows 11")"
assert_contains "summary heading" "# Clean run 2026-12-02" "$out"
assert_contains "summary row with duration" "| up | ok | 1m35s | all healthy |" "$out"
assert_contains "summary row failing" "| dw-tests | FAIL | 20s | 2 failed, 59 passed |" "$out"
assert_contains "summary total" "Total: 2m07s" "$out"
assert_contains "summary result line" "Result: 1 phase failed" "$out"
assert_contains "summary host" "Windows 11" "$out"

: > "$tmp"
phase_record "$tmp" "up" "ok" 5 "x"
out="$(render_summary "$tmp" "2026-12-02" "h")"
assert_contains "summary all green" "Result: every phase passed" "$out"
rm -f "$tmp"

# --- parse_run_state (airflow dags list-runs, plain table) -------------------
runs="$(printf '%s\n' \
  'dag_id               | run_id                               | state   | execution_date            | start_date' \
  '=====================+======================================+=========+===========================+============' \
  'marketplace_pipeline | clean_run_20261202T061313            | success | 2026-12-02T12:13:20+00:00 | 2026-12-02' \
  'marketplace_pipeline | scheduled__2026-12-01T00:00:00+00:00 | running | 2026-12-01T00:00:00+00:00 | 2026-12-02')"
assert_eq "parse_run_state finds the run" "success" "$(printf '%s\n' "$runs" | parse_run_state clean_run_20261202T061313)"
assert_eq "parse_run_state other run" "running" "$(printf '%s\n' "$runs" | parse_run_state scheduled__2026-12-01T00:00:00+00:00)"
assert_eq "parse_run_state missing run" "unknown" "$(printf '%s\n' "$runs" | parse_run_state nope)"

# --- kafka_lag_total (kafka-consumer-groups --describe) ----------------------
lag_out="$(printf '%s\n' \
  'GROUP           TOPIC           PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG             CONSUMER-ID  HOST  CLIENT-ID' \
  'nifi-raw        clickstream     0          100             350             250             consumer-1   /1.2  c1' \
  'nifi-raw        clickstream     1          10              15              5               consumer-1   /1.2  c1')"
assert_eq "kafka_lag_total sums partitions" "255" "$(printf '%s\n' "$lag_out" | kafka_lag_total)"
assert_eq "kafka_lag_total no rows" "unknown" "$(printf 'Consumer group has no active members\n' | kafka_lag_total)"
assert_eq "kafka_lag_total zero" "0" \
  "$(printf '%s\n' 'GROUP TOPIC PARTITION CURRENT-OFFSET LOG-END-OFFSET LAG CONSUMER-ID' 'g t 0 5 5 0 c' | kafka_lag_total)"

# --- wait_until -------------------------------------------------------------
if wait_until 3 1 true; then r=ok; else r=timeout; fi
assert_eq "wait_until succeeds at once" "ok" "$r"
if wait_until 2 1 false; then r=ok; else r=timeout; fi
assert_eq "wait_until times out" "timeout" "$r"

printf '\n%d checks, %d failed\n' "$checks" "$failures"
[ "$failures" -eq 0 ]
