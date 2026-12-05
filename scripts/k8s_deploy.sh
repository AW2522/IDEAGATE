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
SERVICES=(verdict profiles traces tools scouts kb analyst model scorers critic generator orchestrator gateway ui)
# Git Bash on Windows rewrites arguments that start with "/" into Windows paths, which
# would turn `get --raw /readyz` into a request for C:/Program Files/Git/readyz.
export MSYS_NO_PATHCONV=1
k() { kubectl --context "$CONTEXT" "$@"; }

# On this 2-CPU node the API server can stall or restart under load (for example right
# after loading images). Wait until it is ready again instead of failing the deploy.
wait_api() {
  for _ in $(seq 1 60); do
    k get --raw /readyz >/dev/null 2>&1 && return 0
    sleep 5
  done
  echo "API server not ready after 5 minutes" >&2
  return 1
}

apply() {  # apply <kubectl apply arguments>: up to 3 tries, waiting for the API server
  for try in 1 2 3; do
    wait_api
    k apply "$@" && return 0
    echo "   apply failed (try $try of 3), retrying" >&2
  done
  return 1
}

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
OVERLAY=.deploy   # generated files for this deploy (git-ignored)
mkdir -p "$OVERLAY"

# Config ConfigMaps are generated from their single source files in config/.
config_map() {  # config_map <name> <file in config/>
  k -n "$NS" create configmap "$1" --from-file="$2=config/$2"     --dry-run=client -o yaml > "$OVERLAY/$1.configmap.yaml"
  apply -f "$OVERLAY/$1.configmap.yaml" >/dev/null
}
config_map_dir() {  # config_map_dir <name> <folder>: every file of a folder (rubrics/)
  local name="$1" folder="$2"
  k -n "$NS" create configmap "$name" --from-file="$folder/" --dry-run=client -o yaml > "$OVERLAY/$name.configmap.yaml"
  apply -f "$OVERLAY/$name.configmap.yaml" >/dev/null
}
config_map verdict-rules verdict.yaml
config_map tools-config tools.yaml
config_map scouts-config scouts.yaml
config_map analyst-config analyst.yaml
config_map_dir rubrics rubrics

# A throw-away overlay pins every image to this commit's tag (never only `latest`).
{
  echo "apiVersion: kustomize.config.k8s.io/v1beta1"
  echo "kind: Kustomization"
  echo "resources: [../k8s]"
  echo "images:"
  for s in "${SERVICES[@]}"; do echo "  - { name: ideagate-$s, newTag: \"$TAG\" }"; done
} > "$OVERLAY/kustomization.yaml"
apply -k "$OVERLAY"

echo "== Waiting for rollouts"
wait_api
for s in postgres redis; do
  k -n "$NS" rollout status "statefulset/$s" --timeout=300s
done
for d in "${SERVICES[@]}"; do
  k -n "$NS" rollout status "deploy/$d" --timeout=300s
done
echo "== Deployed $TAG"
k -n "$NS" get pods -o wide
