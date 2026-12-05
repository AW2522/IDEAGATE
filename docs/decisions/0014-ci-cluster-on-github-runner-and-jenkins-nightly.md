# 0014: Full cluster in CI on a kind cluster; Jenkins stays the delivery pipeline

Status: accepted (2026-12-05)

## Context

The system is 13 module containers plus Postgres, Redis, CronJobs and an evaluation Job.
The laptop gives WSL 4 GB of RAM: a full minikube deployment takes ~11 minutes to start and
once ran the machine out of memory (ADR 0007). The team wanted the whole cluster tested
reliably without depending on the laptop. The Project Guide (8.2, 9) allows kind, minikube
or k3d, and asks for Jenkins in a container that deploys to a test cluster, smoke-tests it
and runs a nightly full evaluation against the stored baseline.

## Options

| Option | For | Against |
|---|---|---|
| **kind on the GitHub Actions runner (chosen, for CI)** | free; 4 CPUs / 16 GB RAM; fresh cluster on every PR; NetworkPolicy enforced (kind >= 0.24) | throw-away: not a place for demos |
| Managed cloud cluster (AKS, GKE, Oracle k3s) | permanent | card or credits, billing risk, arm64 images (Oracle), setup time |
| Laptop minikube only | already works | RAM limit, slow cold start |
| Jenkins inside GitHub Actions | no laptop | not what the guide describes (Jenkins in a container with the cluster's kubeconfig) |

The whole system requests 0.5 CPU and ~1.6 GB of RAM, so one kind node is enough.

## Decision

1. `.github/workflows/k8s-e2e.yml` builds every image, loads it into a kind cluster, creates
   the Secret (random passwords; the model key from the `LLM_API_KEY` repository secret, or a
   placeholder: model calls then fail cleanly and agents fall back), deploys with
   `scripts/k8s_deploy.sh`, runs `scripts/k8s_smoke.sh` (UI path, verdict engine,
   NetworkPolicy) and the evaluation Job (`scripts/k8s_eval.sh`). Discover is skipped in CI
   (`SMOKE_SKIP_DISCOVER=1`): ~50 model calls per run would use the free daily quota.
2. Jenkins stays as in ADR 0004 (container, SCM polling, registry, minikube) and gains:
   the evaluation image, an automatic `kubectl rollout undo` when the smoke test fails, and a
   nightly timer (`H 2 * * *`) whose build runs the evaluation Job and fails on a drop below
   the baseline. The laptop runs Jenkins + minikube only for the delivery demo.
3. The evaluation is a Job (`k8s/jobs/eval-retrieval.yaml`, image `eval/Dockerfile`), not part
   of the Kustomization, so it runs only when asked. It uses a throwaway database.

## Consequences

- Every pull request proves the full cluster works, independent of the laptop.
- The same scripts run in CI and in Jenkins: one path to keep working.
- Real model calls in CI need the `LLM_API_KEY` repository secret, added by the repository
  owner (the key is never written to the repository).
