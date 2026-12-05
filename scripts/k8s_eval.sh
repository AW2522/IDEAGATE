#!/usr/bin/env bash
# Run the nightly evaluation Job (k8s/jobs/eval-retrieval.yaml) with this commit's image,
# wait for it, print its report and fail when the retrieval quality gate fails.
#   Usage: TAG=<image tag> scripts/k8s_eval.sh
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-ideagate}"
NS=idea-validator
TAG="${TAG:-$(git rev-parse --short=7 HEAD)}"
k() { kubectl --context "$CONTEXT" "$@"; }

k -n "$NS" delete job eval-retrieval --ignore-not-found --wait=true >/dev/null
sed "s|image: ideagate-eval:dev|image: ideagate-eval:$TAG|" k8s/jobs/eval-retrieval.yaml | k apply -f -

# A Job is finished when it is Complete or Failed; wait for whichever comes first.
status=""
for _ in $(seq 1 180); do
  status="$(k -n "$NS" get job eval-retrieval \
    -o jsonpath='{range .status.conditions[?(@.status=="True")]}{.type}{end}')"
  [[ "$status" == *Complete* || "$status" == *Failed* ]] && break
  sleep 10
done
k -n "$NS" logs job/eval-retrieval --tail=40 || true
if [[ "$status" == *Complete* ]]; then
  echo "== Evaluation passed (retrieval gate)"
else
  echo "== Evaluation failed or timed out: ${status:-no status}" >&2
  exit 1
fi
