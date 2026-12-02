#!/usr/bin/env bash
# Helpers for scripts/clean_run.sh. Sourced, never executed. No Docker calls in here.

# fmt_duration SECONDS -> 45s | 1m35s | 1h02m03s
fmt_duration() {
  local s=$1 h m
  h=$((s / 3600))
  m=$(((s % 3600) / 60))
  s=$((s % 60))
  if [ "$h" -gt 0 ]; then
    printf '%dh%02dm%02ds' "$h" "$m" "$s"
  elif [ "$m" -gt 0 ]; then
    printf '%dm%02ds' "$m" "$s"
  else
    printf '%ds' "$s"
  fi
}

# pytest_result: reads pytest output on stdin, prints the final counts ("61 passed", "2 failed, 59 passed").
pytest_result() {
  local line
  line="$(sed -e 's/\x1b\[[0-9;]*m//g' | grep -E '[0-9]+ (passed|failed|error)' | tail -n 1)"
  if [ -z "$line" ]; then
    printf 'no pytest summary'
    return 0
  fi
  printf '%s' "$line" | sed -E -e 's/^[= ]+//' -e 's/[= ]+$//' -e 's/ in [0-9.]+s.*$//'
}

# result_line: reads the output of a phase on stdin and prints its detail for the summary: the text after the
# last "RESULT: " line, or else the last non-empty line cut to 110 characters.
result_line() {
  local all line
  all="$(cat)"
  line="$(printf '%s\n' "$all" | grep '^RESULT: ' | tail -n 1 | sed 's/^RESULT: //')"
  if [ -z "$line" ]; then
    line="$(printf '%s\n' "$all" | grep -v '^[[:space:]]*$' | tail -n 1 | cut -c1-110)"
  fi
  printf '%s' "$line"
}

# phase_record FILE NAME STATUS SECONDS DETAIL: appends one tab-separated line.
phase_record() {
  printf '%s\t%s\t%s\t%s\n' "$2" "$3" "$4" "$5" >> "$1"
}

total_seconds() {
  awk -F '\t' '{ t += $3 } END { print t + 0 }' "$1"
}

failed_count() {
  awk -F '\t' '$2 == "FAIL" { n++ } END { print n + 0 }' "$1"
}

# render_summary FILE DATE HOST: Markdown summary on stdout.
render_summary() {
  local file=$1 day=$2 host=$3 failed total
  failed="$(failed_count "$file")"
  total="$(total_seconds "$file")"
  printf '# Clean run %s\n\n' "$day"
  printf 'Host: %s\n\n' "$host"
  printf '| Phase | Status | Time | Detail |\n|---|---|---:|---|\n'
  while IFS="$(printf '\t')" read -r name status secs detail; do
    printf '| %s | %s | %s | %s |\n' "$name" "$status" "$(fmt_duration "$secs")" "$detail"
  done < "$file"
  printf '\nTotal: %s\n\n' "$(fmt_duration "$total")"
  if [ "$failed" -eq 0 ]; then
    printf 'Result: every phase passed\n'
  elif [ "$failed" -eq 1 ]; then
    printf 'Result: 1 phase failed\n'
  else
    printf 'Result: %s phases failed\n' "$failed"
  fi
}

# parse_run_state RUN_ID: reads the table printed by `airflow dags list-runs` on stdin and prints the state
# of that run (success, running, failed, queued ...) or "unknown".
parse_run_state() {
  awk -F '|' -v id="$1" '
    { gsub(/^ +| +$/, "", $2); gsub(/^ +| +$/, "", $3) }
    $2 == id { print $3; found = 1; exit }
    END { if (!found) print "unknown" }'
}

# kafka_lag_total: reads `kafka-consumer-groups --describe` on stdin and prints the total LAG, or "unknown".
kafka_lag_total() {
  awk '$6 ~ /^[0-9]+$/ { s += $6; n++ } END { if (n == 0) print "unknown"; else print s }'
}

# wait_until TIMEOUT_S INTERVAL_S CMD...: polls CMD until it succeeds; returns 1 on timeout.
wait_until() {
  local timeout=$1 interval=$2 start
  shift 2
  start=$(date +%s)
  while true; do
    if "$@" > /dev/null 2>&1; then
      return 0
    fi
    if [ $(($(date +%s) - start)) -ge "$timeout" ]; then
      return 1
    fi
    sleep "$interval"
  done
}
