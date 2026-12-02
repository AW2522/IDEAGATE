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
