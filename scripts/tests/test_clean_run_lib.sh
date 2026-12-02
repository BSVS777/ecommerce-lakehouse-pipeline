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

# --- wait_until -------------------------------------------------------------
if wait_until 3 1 true; then r=ok; else r=timeout; fi
assert_eq "wait_until succeeds at once" "ok" "$r"
if wait_until 2 1 false; then r=ok; else r=timeout; fi
assert_eq "wait_until times out" "timeout" "$r"

printf '\n%d checks, %d failed\n' "$checks" "$failures"
[ "$failures" -eq 0 ]
