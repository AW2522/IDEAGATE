#!/usr/bin/env bash
# Create or update the `app-secrets` Secret from the local .env file.
# Secrets never go into git; on CI/Jenkins they come from the credential store instead.
#   Usage: scripts/k8s_secrets.sh [path/to/.env]
set -euo pipefail

ENV_FILE="${1:-.env}"
NS=idea-validator
CONTEXT="${KUBE_CONTEXT:-ideagate}"

[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE (copy .env.example)"; exit 1; }

get() { grep -E "^$1=" "$ENV_FILE" | head -n1 | cut -d= -f2- | tr -d '\r'; }

PG_USER="$(get POSTGRES_USER)"
PG_PASS="$(get POSTGRES_PASSWORD)"
JWT="$(get JWT_SECRET)"
[ -n "$PG_USER" ] && [ -n "$PG_PASS" ] && [ -n "$JWT" ] || {
  echo "POSTGRES_USER, POSTGRES_PASSWORD and JWT_SECRET must be set in $ENV_FILE"; exit 1;
}

kubectl --context "$CONTEXT" apply -f k8s/namespace.yaml >/dev/null
kubectl --context "$CONTEXT" -n "$NS" create secret generic app-secrets \
  --from-literal=POSTGRES_USER="$PG_USER" \
  --from-literal=POSTGRES_PASSWORD="$PG_PASS" \
  --from-literal=DATABASE_URL="postgresql+psycopg://$PG_USER:$PG_PASS@postgres:5432/ideagate" \
  --from-literal=JWT_SECRET="$JWT" \
  --from-literal=LLM_API_KEY="$(get LLM_API_KEY)" \
  --from-literal=GITHUB_TOKEN="$(get GITHUB_TOKEN)" \
  --dry-run=client -o yaml | kubectl --context "$CONTEXT" apply -f -
echo "app-secrets updated in namespace $NS"
