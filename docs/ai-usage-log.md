# AI-usage log

Required by the project rules (Description 1.3, Guide 11.2). Record what AI wrote,
what we changed and why. Keep it updated with each pull request.

| Date | Tool | What we asked for | What we changed | Why |
|------|------|-------------------|-----------------|-----|
| 2026-12-02 | Claude Code | Requirements analysis, architecture proposal, Phase 0 repository skeleton (shared schemas, verdict config, compose, CI) | | |
| 2026-12-02 | Claude Code | M11 Verdict Engine: rules, sensitivity, what-if, API, Dockerfile, unit tests, smoke test, decision record 0002 | | |
| 2026-12-02 | Claude Code | M2 Profile service: layered routes/services/repositories, Alembic migration, auth (scrypt + JWT), Redis verdict cache, tests, decision record 0003 | | |
| 2026-12-02 | Claude Code | M1 gateway (JWT, Redis rate limits, upstream error mapping, contract tests) and React UI (login, profile, ideas, component tests, nginx with runtime gateway address) | | |
| 2026-12-02 | Claude Code | First Kubernetes deployment (manifests, deploy and secret scripts, kubeconform CI job); fixed UI image CVE and CI matrix fail-fast | Probe timeouts raised after the 1 s default restarted a healthy Postgres; Redis moved to a StatefulSet with a volume | Found while deploying on minikube |
| 2026-12-03 | Claude Code | Jenkins pipeline in a container (Jenkinsfile, Configuration as Code, local registry, cluster smoke-test script, pinned plugins with checksums), decision record 0004 | Plugin lock file was first written with CRLF line endings on Windows and failed checksum checks; fixed to always write LF | Found while building the Jenkins image |
| 2026-12-03 | Claude Code | M13 tracing (shared Tracer and Budget, trace service with JSON lines + Postgres index) and M3 orchestrator (state machines, parallel agents with retries/timeouts, budget stop with approval, what-if/challenge re-runs, stub agents), gateway run routes with SSE, decision record 0005 | Fixed a live stream that ended one event early (the final `done` state was missing); M13 status now updated before the state is shown; one approval always covers the waiting step | Found by checking the stream through nginx on compose and by a new regression test |
| 2026-12-03 | Claude Code | M5 tool layer (allow-list, robots.txt, Redis rate limits and cache, retries, manual redirects, size cap, sanitiser, HN/GitHub/YC connectors) and M4 scouts (raw_items table via migration 0002, gzip snapshots, CronJob entry point, on-demand API), real scouts in M3 Discover, k8s manifests with CronJobs, decision record 0006 | Scouts image crashed at start: the default config path was computed from the repository layout at import time, which does not exist in the image; now computed only when SCOUTS_CONFIG is unset, with a regression test | Found by the live compose run, not by the unit tests |
