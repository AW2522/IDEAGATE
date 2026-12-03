#!/usr/bin/env bash
# Build every module image tagged with the commit SHA, load it into the local cluster,
# apply the manifests with that tag, and wait for each rollout to finish.
#   Usage: scripts/k8s_deploy.sh            (tag = current commit)
#          TAG=abc1234 scripts/k8s_deploy.sh
#          SKIP_BUILD=1 TAG=abc1234 scripts/k8s_deploy.sh   (images already in the cluster;
#                                                           used by the Jenkins pipeline)
set -euo pipefail

PROFILE="${MINIKUBE_PROFILE:-ideagate}"
CONTEXT="${KUBE_CONTEXT:-ideagate}"
NS=idea-validator
TAG="${TAG:-$(git rev-parse --short=7 HEAD)}"
SERVICES=(verdict profiles traces tools scouts orchestrator gateway ui)
k() { kubectl --context "$CONTEXT" "$@"; }

if [[ "${SKIP_BUILD:-0}" == "1" ]]; then
  echo "== Skipping build: expecting images tagged $TAG to be in the cluster already"
else
  echo "== Building and loading images with tag $TAG"
  for s in "${SERVICES[@]}"; do
    docker build -q -f "services/$s/Dockerfile" -t "ideagate-$s:$TAG" . >/dev/null
    minikube -p "$PROFILE" image load "ideagate-$s:$TAG"
    echo "   ideagate-$s:$TAG"
  done
fi

echo "== Applying manifests"
# Config ConfigMaps are generated from their single source files in config/.
config_map() {
  k -n "$NS" create configmap "$1" --from-file="$2=config/$2" \
    --dry-run=client -o yaml | k apply -f - >/dev/null
}
config_map verdict-rules verdict.yaml
config_map tools-config tools.yaml
config_map scouts-config scouts.yaml

# A throw-away overlay pins every image to this commit's tag (never only `latest`).
OVERLAY=.deploy
mkdir -p "$OVERLAY"
{
  echo "apiVersion: kustomize.config.k8s.io/v1beta1"
  echo "kind: Kustomization"
  echo "resources: [../k8s]"
  echo "images:"
  for s in "${SERVICES[@]}"; do echo "  - { name: ideagate-$s, newTag: \"$TAG\" }"; done
} > "$OVERLAY/kustomization.yaml"
k apply -k "$OVERLAY"

echo "== Waiting for rollouts"
for s in postgres redis; do
  k -n "$NS" rollout status "statefulset/$s" --timeout=300s
done
for d in "${SERVICES[@]}"; do
  k -n "$NS" rollout status "deploy/$d" --timeout=300s
done
echo "== Deployed $TAG"
k -n "$NS" get pods -o wide
