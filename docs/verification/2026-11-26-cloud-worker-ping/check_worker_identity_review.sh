#!/usr/bin/env bash
set -uo pipefail
BACKEND_CONTAINER=synthetic-api
# Stub only: no Docker, network, or product calls.
timeout() { printf '%s\n' "$CASE_OUTPUT"; return "$CASE_RC"; }
check() {
    local ping
    if ping=$(timeout 45 docker exec "${BACKEND_CONTAINER}" \
        timeout -k 5 30 celery -A src.celery_app:celery_app inspect ping --timeout 5 2>&1 | tail -n 5) &&
        printf '%s\n' "${ping}" | grep -Eq '^[[:space:]]*pong[[:space:]]*$'; then
        return 0
    fi
    return 1
}
fail=0; total=0
case_check() {
    local label="$1" expected="$2" actual
    CASE_RC="$3"; CASE_OUTPUT="$4"
    if check; then actual=0; else actual=1; fi
    total=$((total+1))
    if [[ "$actual" == "$expected" ]]; then result=PASS; else result=FAIL; fail=$((fail+1)); fi
    printf '%s expected=%s actual=%s %s\n' "$label" "$expected" "$actual" "$result"
}
case_check target_only 0 0 $'-> celery@target: OK\n        pong\n\n1 node online.'
case_check unrelated_only 1 0 $'-> celery@other: OK\n        pong\n\n1 node online.'
case_check target_and_other 0 0 $'-> celery@target: OK\n        pong\n-> celery@other: OK\n        pong\n\n2 nodes online.'
case_check no_reply 1 69 'Error: No nodes replied within time constraint'
case_check wrong_node_nonzero 1 124 $'-> celery@other: OK\n        pong'
printf 'total=%s mismatch=%s\n' "$total" "$fail"
[[ "$fail" == 0 ]]
