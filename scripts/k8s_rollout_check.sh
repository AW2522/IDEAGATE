#!/usr/bin/env bash
# Rollout and rollback on the deployed cluster, using the verdict engine (M11):
#   1. roll out a new version (the same image under a new tag) and wait for it;
#   2. roll out a broken version (an image that does not exist): the rollout stalls and,
#      because maxUnavailable is 0, the old pod keeps answering;
#   3. roll back with `kubectl rollout undo` and check the service is healthy on version 2.
# Exits non-zero if any step does not behave like that.
#   Usage: TAG=<loaded image tag> scripts/k8s_rollout_check.sh
#          LOAD="kind load docker-image --name ideagate" (how to load the new tag; default kind)
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-ideagate}"
NS=idea-validator
TAG="${TAG:?set TAG to the image tag that is deployed}"
LOAD="${LOAD:-kind load docker-image --name ideagate}"
PORT="${VERDICT_PORT:-18012}"
export MSYS_NO_PATHCONV=1
k() { kubectl --context "$CONTEXT" -n "$NS" "$@"; }
image() { k get deploy/verdict -o jsonpath='{.spec.template.spec.containers[0].image}'; }

pf=""
cleanup() { [ -n "$pf" ] && kill "$pf" 2>/dev/null || true; }
trap cleanup EXIT
healthy() {  # healthy: the verdict Service answers /health (through a fresh port-forward)
  cleanup
  k port-forward svc/verdict "$PORT:8000" >/dev/null 2>&1 &
  pf=$!
  for _ in $(seq 1 20); do
    curl -sf "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

echo "== Version 1 running: $(image)"
k rollout status deploy/verdict --timeout=120s

echo "== Rollout: version 2 (ideagate-verdict:$TAG-v2)"
docker tag "ideagate-verdict:$TAG" "ideagate-verdict:$TAG-v2"
$LOAD "ideagate-verdict:$TAG-v2"
k set image deploy/verdict "verdict=ideagate-verdict:$TAG-v2"
k annotate deploy/verdict kubernetes.io/change-cause="version 2 ($TAG-v2)" --overwrite
k rollout status deploy/verdict --timeout=180s
healthy && echo "verdict healthy on $(image)"

echo "== Rollout: broken version 3 (image that does not exist)"
k set image deploy/verdict "verdict=ideagate-verdict:does-not-exist"
k annotate deploy/verdict kubernetes.io/change-cause="version 3 (broken image)" --overwrite
if k rollout status deploy/verdict --timeout=45s; then
  echo "the broken rollout should not have finished" >&2
  exit 1
fi
echo "rollout of version 3 stalled, as expected"
k get pods -l app=verdict
healthy && echo "the old pod still serves while version 3 cannot start"

echo "== Rollback: kubectl rollout undo"
k rollout undo deploy/verdict
k rollout status deploy/verdict --timeout=180s
test "$(image)" = "ideagate-verdict:$TAG-v2"
healthy && echo "verdict healthy again on $(image)"
k rollout history deploy/verdict
k get pods -l app=verdict
echo "== Rollout and rollback passed"
