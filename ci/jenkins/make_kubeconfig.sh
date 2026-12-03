#!/usr/bin/env bash
# Write ci/jenkins/kubeconfig: the `ideagate` cluster credentials, pointed at the API server
# address that works from inside minikube's Docker network (https://ideagate:8443, which is in
# the API server certificate). The file holds a client key: it is git-ignored, never commit it.
# Run again if the cluster is recreated.
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-ideagate}"
OUT="$(dirname "$0")/kubeconfig"

kubectl config view --minify --flatten --context "$CONTEXT" \
  | sed -E "s#server: https://[^[:space:]]+#server: https://${CONTEXT}:8443#" > "$OUT"
chmod 600 "$OUT"
echo "wrote $OUT (server https://${CONTEXT}:8443)"
