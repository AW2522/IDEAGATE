#!/usr/bin/env bash
# Smoke-test the deployed cluster: port-forward the UI and the verdict engine, then run the
# end-to-end smoke tests through them. Exits non-zero on the first failure, so the Jenkins
# pipeline stops.
#   Usage: scripts/k8s_smoke.sh
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-ideagate}"
NS=idea-validator
UI_PORT="${UI_PORT:-18080}"
VERDICT_PORT="${VERDICT_PORT:-18011}"
PYTHON="${PYTHON:-python3}"

pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT

forward() {  # forward <service> <local port> <service port>
  kubectl --context "$CONTEXT" -n "$NS" port-forward "svc/$1" "$2:$3" >/dev/null 2>&1 &
  pids+=("$!")
}

wait_for() {  # wait_for <url>: up to 30 s for the port-forward to accept connections
  for _ in $(seq 1 30); do
    if "$PYTHON" -c "import sys,urllib.request; urllib.request.urlopen(sys.argv[1], timeout=2)" "$1" \
      2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  echo "port-forward to $1 did not come up" >&2
  return 1
}

forward ui "$UI_PORT" 8080
forward verdict "$VERDICT_PORT" 8000
wait_for "http://127.0.0.1:$UI_PORT/healthz"
wait_for "http://127.0.0.1:$VERDICT_PORT/health"

echo "== Smoke test: browser path (ui -> gateway -> profiles -> Postgres/Redis)"
"$PYTHON" scripts/smoke_stack.py "http://127.0.0.1:$UI_PORT"
echo "== Smoke test: verdict engine"
"$PYTHON" scripts/smoke_verdict.py "http://127.0.0.1:$VERDICT_PORT"
echo "== Network policy: only M5 reaches the internet"
bash scripts/k8s_netpol_check.sh
echo "== Smoke tests passed"
