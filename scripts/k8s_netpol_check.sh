#!/usr/bin/env bash
# Prove the NetworkPolicy works (k8s/network-policy.yaml): from inside running pods,
#  - M5 (tools) reaches an allow-listed site on the internet;
#  - another pod (scouts) cannot reach the internet, but can still reach M5 in the cluster.
# Exits non-zero if any of the three is wrong.
#   Usage: scripts/k8s_netpol_check.sh
set -euo pipefail

CONTEXT="${KUBE_CONTEXT:-ideagate}"
NS=idea-validator
SITE=https://hn.algolia.com/api/v1/search?hitsPerPage=1

# Exit code of the Python one-liner: 0 = connected, 1 = blocked or failed.
probe() {  # probe <deployment> <url>
  kubectl --context "$CONTEXT" -n "$NS" exec "deploy/$1" -- python -c "
import sys, urllib.request
try:
    urllib.request.urlopen(sys.argv[1], timeout=8).read(64)
except Exception as exc:
    print(type(exc).__name__, exc)
    sys.exit(1)
" "$2" >/dev/null 2>&1
}

fail=0
check() {  # check <label> <expected: open|blocked> <deployment> <url>
  if probe "$3" "$4"; then got=open; else got=blocked; fi
  if [[ "$got" == "$2" ]]; then echo "ok     $1: $got"; else echo "FAIL   $1: $got (expected $2)"; fail=1; fi
}

check "tools -> internet (HTTPS)" open tools "$SITE"
check "scouts -> internet" blocked scouts "$SITE"
check "scouts -> tools (in cluster)" open scouts http://tools:8000/health

[[ "$fail" == 0 ]] && echo "NETWORK POLICY CHECK PASSED" || { echo "NETWORK POLICY CHECK FAILED"; exit 1; }
