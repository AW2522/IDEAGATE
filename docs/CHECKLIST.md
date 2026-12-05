# IdeaGate project checklist

Everything the brief requires (`Project.pdf` and `Project_Guide.pdf`), in build order.
An item is ticked only when it is **built and verified** (tests or a demonstrated run). PR numbers
show where the work was reviewed. Update this file in the same pull request that finishes an item.

Legend: `[x]` done and verified · `[ ]` to do · *(PR #n)* where it was delivered

---

## Phase 0: Setup and environment

- [x] Project has its own git repository; public GitHub repo `AW2522/IDEAGATE` *(main)*
- [x] Monorepo layout: `services/`, `libs/`, `jobs/`, `config/`, `rubrics/`, `eval/`, `k8s/`, `docs/` *(main)*
- [x] Shared data schemas defined once (Pydantic) and exported to `schemas/*.json` *(main)*
- [x] `.env.example` with names only, no secrets; `.gitignore`, `.gitattributes` (LF), `.dockerignore`
- [x] `docker-compose.yml` for local development (Postgres + pgvector, Redis, services)
- [x] GitHub Actions workflow on every pull request *(main)*
- [x] `main` protected by a ruleset: pull requests only, 1 approval, required checks, no bypass, no force-push or deletion
- [x] Jehangir added as collaborator (`jehangirahmed871-create`, accepted; he reviewed and approved 16 pull requests)
- [x] Laptop setup: Docker data, minikube, temp, pip/npm/Hugging Face caches on `D:`; WSL capped at 4 GB RAM
- [ ] Both members can run `pytest` and `docker compose up` from the README *(checked by Muhammad Abdul Wadood on a fresh clone on 2026-12-05; Jehangir has no local copy of the project, so not checked by him)*

## Phase 1: Walking skeleton (thin end-to-end, then Kubernetes early)

### M11 Verdict Engine *(PR #1)*
- [x] Plain code, no LLM; same input gives same output (tested)
- [x] Hard gates in order: evidence, feasibility, risk, duplicate, each with a named reason
- [x] Weighted score from goal presets; confidence formula; abstain below 0.5
- [x] Thresholds T_go / T_no and floor (first five dimensions)
- [x] Challenge penalties (-0.5 per accepted objection, max -1.0; confidence -0.1)
- [x] Sensitivity check (weights +/-20 %, least confident score +/-1) giving STABLE / BORDERLINE
- [x] What-would-make-GO search and `POST /whatif` producing the next version
- [x] Rules in `config/verdict.yaml` (ConfigMap later)
- [x] Unit tests for every gate, threshold edge, sensitivity check and what-if; worked example 5.4 reproduced
- [x] Dockerfile (multi-stage, non-root, pinned); smoke test passes against the container

### M2 Profile, Session and Cache *(PR #2)*
- [x] Layered backend: routes, services, repositories
- [x] Alembic migration for all application tables; upgrade/downgrade tested
- [x] Register and log in (scrypt hashes, JWT); profile stored and editable
- [x] Ideas, versions, verdicts and per-dimension scores stored (history for U9)
- [x] Redis verdict cache; key includes profile, rubric, weights and engine versions; hits visible on `/metrics`
- [x] Verified against real Postgres and Redis with `docker compose` (smoke test)

### M1 Web UI and API Gateway *(PR #4)*
- [x] Gateway: the only entrance; JWT auth (user id only from the token); forwards to M2
- [x] API address set at runtime: gateway reads service URLs from env; UI nginx reads `GATEWAY_URL` at start
- [x] Rate limits in Redis (shared by all replicas, `Retry-After`) and input validation
- [x] Upstream failures hidden: unreachable service 503, upstream crash 502 with no internals
- [x] UI pages: login/register, profile, ideas list and create
- [x] UI pages: Validate, Discover, verdict card (module tabs + dimension filter), history, compare *(every API call verified live through nginx; rendering by vitest)*
- [x] Live progress stream (SSE): running agent, tool calls, spend (fetch-based stream with polling fallback)
- [x] Approval prompt for expensive steps (shown in the live run panel)
- [x] Component tests (UI) in CI; gateway contract tests against the real M2 code

### M3 Orchestrator *(stub agents until M4-M12 exist; ADR 0005)*
- [x] Discover and Validate as testable state machines *(pure `transition()`, `test_states.py`)*
- [x] Parallel agents, retries and timeouts *(6 scorers + estimator, 3 scouts; timeout, 2 retries with backoff; failed scorer abstains)*
- [x] Stop at budget and ask the user *(`needs_approval` before the step; approve/reject via `/runs/{id}/approval`; verified on compose)*
- [x] Re-run only what changed (what-if, challenge) *(what-if runs only M11; challenge only critic + M11; cache hit runs no agent)*
- [x] Every decision traced *(each state transition, agent attempt and service call is a trace step)*

### M13 AgenticOps (first part)
- [x] Trace record for every step under one run id (JSON lines + index in Postgres) *(verified on compose: files on the volume, rows in `traces_index`)*
- [x] `GET /runs/{id}/trace` *(through the gateway; owner only)*

### First deployment
- [x] minikube with a NetworkPolicy-enforcing CNI (Calico) *(profile `ideagate`)*
- [x] Namespace `idea-validator`; Deployments and Services for the modules built so far *(M1 gateway + UI, M2, M3, M4, M5, M11, M13; M4 and M13 with a PVC)*
- [x] Postgres and Redis as StatefulSet/PVC; ConfigMaps and Secrets *(Secret created from `.env` by `scripts/k8s_secrets.sh`)*
- [x] Jenkins in a container: build, tag by SHA, push, deploy, smoke test *(`ci/jenkins/`, `Jenkinsfile`; run #1 green, run #2 failed at push with later stages skipped)*

## Phase 2: Knowledge

### M5 Tool Layer
- [x] Connectors for each source; domain allow-list; per-domain rate limits *(hn, github, yc; Redis per-host minute window shared by replicas; ADR 0006)*
- [x] robots.txt respected; clear User-Agent; cache; back-off on errors *(40 M5 tests; live run against the real APIs)*
- [x] Sanitiser strips instructions aimed at models *(removed phrases counted in metrics and per item)*
- [x] `POST /fetch`; the only module allowed to reach the internet *(enforced by NetworkPolicy, ADR 0007)*

### M4 Scout agents
- [x] At least 3 sources (Hacker News, GitHub, YC directory) *(live: 5,600 raw items: HN 1,905, GitHub 695, YC 3,000)*
- [x] Scheduled (CronJob) and on demand; per-source failure handling *(3 CronJobs run on minikube: 5,595 items; failed query reported, rest kept, job exits 1)*
- [x] Internet access only through M5 *(scouts only call M5's /connectors; NetworkPolicy blocks their own internet access)*

### M6i Ingestion jobs
- [x] Fetched pages become idea cards: dedupe, chunk, embed, index *(5,605 raw items → 5,525 cards + 80 duplicates, 6,501 embedded chunks, HNSW + full-text indexes; ADR 0008)*
- [x] Repeatable without duplicates *(card id from the source item, content hash skips unchanged cards; re-run reads 0 items in 3 s; tests on real Postgres)*
- [x] At least 1,500 cards from at least 3 sources; snapshot kept *(5,525 cards: YC 2,992, HN 1,842, GitHub 691; M4 keeps gzip snapshots)*

### M6 Knowledge Base (RAG)
- [x] Hybrid search (pgvector + full text) with reranking *(RRF of both, cross-encoder over the top 30)*
- [x] Filters by date, source and niche; card ids on every evidence item *(evidence ids `card_x#cN`)*
- [x] Freshness and coverage tracking *(`GET /stats` + Prometheus gauges: cards per source, newest item, last ingest, niche coverage)*
- [x] Retrieval quality on at least 20 hand-written queries; CI gate fails below baseline *(24 queries, `retrieval` job; hybrid + rerank recall@10 0.87, MRR 0.95)*

### M7 Niche and Trend Analyst
- [x] Cards clustered into named niches *(k-means on card embeddings, k by silhouette, names from distinctive words; 12 niches from 5,525 cards; ADR 0009)*
- [x] Monthly time series; rising, flat and saturated niches *(24-month `niche_stats`; trend from per-source share; 5 / 5 / 2 on real data)*
- [x] List of gaps feeding M8 and M9 *(`GET /gaps` with evidence ids; `POST /niches/match` for Discover and the trend feature)*

## Phase 3: Agents and user workflows

### M9 Validation agents
- [x] Four scorers in parallel: Demand/Pain, Competition/Differentiation, Feasibility, Risk *(one call per dimension, six in parallel from M3; live on Groq)*
- [x] Own rubric, tools and output schema each; computed features plus model judgment *(0.7 model + 0.3 features; M7 niche trend as a tool)*
- [x] Every score cites evidence ids, otherwise the scorer abstains *(invented ids dropped; replay tests)*
- [x] Versioned rubric files (anchors 0-5, an example per level) for all six dimensions

### M12 Critic and Guardrails
- [x] Claim check against evidence (`POST /check`) *(rules, then the model; unverified = rejected; live challenge tests)*
- [x] Injection defence: fetched text is data *(shared patterns in M5 and M12; quotes marked as data in every prompt; poisoned evidence never supports a claim)*
- [x] Input rail; approval above budget *(`POST /screen` before retrieval; budget stop with approval in M3)*

### M8 Idea Generator agents
- [x] Ideator, Gap Analyst and Skeptic debate (at most 3 rounds) *(M12 checks every objection; live on compose)*
- [x] Every idea cites its gap evidence; ideas defeated with evidence are dropped *(foreign ids rejected by code; replay tests)*
- [x] Ideas fit the profile; no renamed copies of existing products *(profile and interests in the prompt and gap choice; Skeptic compares with similar products; survivors are validated)*

### User stories (Description Section 2)
- [x] U1 Sign up, log in, save a profile that changes later recommendations *(saving bumps the profile version, which misses the verdict cache; goal weights and hours come from the profile: tests show the same idea GO for a course project and PIVOT for a startup, and NO-GO with fewer hours)*
- [x] U2 Discover: ranked ideas, each with a verdict and short reason
- [x] U3 Watch the agents work live (agent, tool calls, spend)
- [x] U4 Approve or decline an expensive deep search (cost stated, waits)
- [x] U5 Validate own idea; only result-changing clarifying questions *(M9 `POST /clarify`, plain rules: stack, kind of user data, own model on a laptop, asked only when the idea text leaves it out and never what the profile holds; a test shows every answer changes a computed feature of the dimensions it names; the UI asks before a new idea is validated, answers are optional and stored in the idea text)*
- [x] U6 Verdict card: verdict, gates, six scores with evidence links, weights, confidence, stability
- [x] U7 "What would make this GO?" with version 2 computed by the engine
- [x] U8 Challenge a claim: critic defends or removes it
- [x] U9 History, versions, compare two ideas on all six dimensions
- [x] U10 INSUFFICIENT EVIDENCE explains what was missing

## Phase 4: Fine-tuning (M10, M10t)

- [x] At least 300 (idea, evidence, dimension) examples covering all dimensions and score levels *(511 rows after review: train 403, val 48, test 60; every dimension and score level 0-5; `finetune/data/`)*
- [x] At least 60 checked by hand and marked; split by idea (80/20); labelled set never used for training *(60 test rows: AI second pass in `review.json` (8 fixed, 36 dropped), then checked by both members with the sheet `docs/review/finetune-test-labels.md` and recorded with `scripts/review_sheets.py --confirm` on 2026-12-06; split by idea; retrieval labelled cards excluded)*
- [x] LoRA/QLoRA on a 1B-3B model (Colab/Kaggle); settings recorded in the repo *(QLoRA, Qwen2.5-1.5B-Instruct, Kaggle T4; `finetune/train_settings.json`: rank 16, lr 2e-4, 3 epochs, val loss 0.570 / 0.535 / 0.531)*
- [x] Merged and quantised (GGUF); served in its own container with `/score`, `/health`, `/ready` *(model pod: llama.cpp + `/score`, `/health`, `/ready`; deployed and Ready in the CI kind cluster, run 47521901398)*
- [x] Output validated; retry once, then fall back to the hosted model (Groq) and log it *(M10 role answers 502 after one retry; M9 falls back, counts `scorer_model_fallbacks_total` and logs; tests in `services/scorers/tests`)*
- [x] Comparison table: base vs fine-tuned vs hosted (MAE, within-1, valid JSON, real evidence ids, latency, cost) *(`finetune/results/comparison.md`, ADR 0013; base and fine-tuned on all 60 rows, the three models on the same rows the Groq free quota allowed)*
- [x] One case where fine-tuning did not help, explained *(risk dimension, ADR 0013)*

## Phase 5: AgenticOps and tuning

- [x] Budgets on tokens, pages, steps and cost per run (orchestrator and tool layer) *(orchestrator: tokens, pages, steps and cost with an approval stop; tool layer: M3 sends the run id to M4, which passes it to M5 as `X-Run-Id`; M5 holds each run to `run_budget` in `config/tools.yaml` (60 network requests, 40 MB; cache answers free) and answers 429 with a one-hour Retry-After, `GET /budget/{run}` shows the use; tests in M5, M4 and M3)*
- [x] Prompt and rubric registry; every verdict records versions *(`rubrics/` with set version `r1`, mounted as a ConfigMap; every verdict stores engine, rubrics and weights versions, which are also in the cache key)*
- [x] Replay command re-runs a stored run with recorded tool results *(`python -m orchestrator_service.replay <run>`: the recorded M11 request goes to M11 again; tests on the real M11)*
- [ ] Evaluation harness as a Kubernetes Job and nightly in Jenkins *(Job `k8s/jobs/eval-retrieval.yaml` passed in the CI kind cluster; Jenkins nightly stage added and its timer created, first nightly run pending)*
- [x] Drift report after each ingestion (freshness, coverage, verdict distribution) *(`kb_service.drift`, printed by every ingest run and at `GET /drift`; on the local data it flagged fewer new GitHub and YC items)*
- [x] Dashboard: cost per verdict, latency per agent, cache hit rate, fallbacks, approvals, blocked injections *(M13 `GET /dashboard` and `/dashboard.html`)*
- [x] Behaviour tests with recorded responses: invalid JSON, tool timeout, empty source, poisoned page *(scorers and generator: invalid JSON twice; runner and scorers: timeouts; scouts: nothing found; tools: recorded HN/YC responses with an injected instruction removed)*
- [x] Labelled set (clear GO, clear NO-GO, borderline, thin evidence), labelled by both members *(28 cases in `eval/verdict/cases.json`; expected verdicts drafted by AI, checked by both members with `docs/review/verdict-cases.md`, `reviewed_by` set on 2026-12-06)*
- [x] Confusion matrix before and after tuning; false GO reported separately; final values in the ConfigMap *(`eval/verdict/results.md`: 2 false GOs with w1, none with w2 = floor 2.0, min confidence 0.6, in `config/verdict.yaml`; a unit test keeps it)*

## Phase 6: Platform (M14)

### GitHub Actions (every pull request, all required)
- [x] Lint and type checks
- [x] Unit tests including the Verdict Engine
- [x] Docker build and image scan (Trivy)
- [x] Component tests (UI)
- [x] Retrieval quality gate *(`retrieval` job, PR #10)*
- [x] Kubernetes manifest validation *(kubeconform `manifests` job, green on PR #6)*

### Jenkins (after merge and nightly)
- [x] Checkout, build and tag by commit SHA, push to registry *(local `registry:3` on localhost:5001)*
- [x] Deploy to the test cluster, smoke test; a failure stops the pipeline *(`scripts/k8s_smoke.sh`)*
- [ ] Nightly full evaluation compared with the stored baseline *(stage `Nightly evaluation` on timer `H 2 * * *`, Jenkinsfile validated by the Jenkins linter; first nightly run pending)*
- [x] SCM polling (webhooks cannot reach a laptop) *(every 5 min; run #3 was started by an SCM change)*

### Docker
- [x] One image per module (at least 6 distinct), multi-stage, non-root, pinned, tagged by SHA, scanned *(15 images; Trivy scan per image in CI)*

### Kubernetes
- [x] Deployments and Services for M1, M3, M5, M6, M7, M8, M9, M10, M11, M12, M13 *(all deployed, rolled out and smoke-tested in the CI kind cluster on every PR, M10 included)*
- [x] StatefulSet/PVC for Postgres and Redis; CronJobs for scouts and ingestion; Job for evaluation *(StatefulSets, scout/kb-ingest/analyst CronJobs and the evaluation Job deployed in the CI cluster; the Job passes the retrieval gate there)*
- [x] ConfigMaps (weights, thresholds, budgets, rubrics) and Secrets (API keys, DB password) *(`verdict-rules`, `app-config` budgets, `rubrics`; Secret `app-secrets` from `scripts/k8s_secrets.sh`)*
- [x] Liveness and readiness probes; requests and limits measured with `kubectl top` *(M1-M5, M11, M13, Postgres, Redis on minikube; every pod in the CI kind cluster after the smoke tests (k8s e2e run 47526634853, job summary): kb 348 Mi, analyst 70 Mi, generator 45 Mi, scorers 46 Mi, critic 42 Mi, model 774 Mi llama + 52 Mi api, all within their requests and limits; startup probes on the Python services)*
- [x] HorizontalPodAutoscaler on the gateway *(1-3 replicas at 70% CPU; seen scaling to 2)*
- [x] NetworkPolicy: default deny, only M5 reaches the internet; tested from M5 and from another pod *(`scripts/k8s_netpol_check.sh`, run by `k8s_smoke.sh` and so by Jenkins; ADR 0007)*
- [x] Ingress as the single entry point *(ingress-nginx in the CI cluster: page, API, 401 without a token, other hosts 404)*
- [x] Rolling update (maxUnavailable 0) and `kubectl rollout undo` demonstrated *(`scripts/k8s_rollout_check.sh` in the k8s e2e job; `docs/screenshots/47`)*

### Git workflow
- [x] One issue per task, linked to its pull request *(#20-#43, recorded on 2026-12-05 after the work and linked to the PR that delivered it; #37-#43 close when #11 merges)*
- [x] Conventional commits
- [x] Both members author and review pull requests *(Muhammad Abdul Wadood authored #1-#19 and #44 and reviewed #45; Jehangir Ahmed authored #45 and reviewed #1-#6, #8-#17 and #44)*
- [x] One merge conflict created on purpose and resolved in a pull request (screenshot) *(PRs #18 and #19 changed the same README lines; #19 resolved it with a merge commit keeping both columns; `docs/screenshots/03`, `04`)*

## Submission

### Report (PDF, at most 10 pages without screenshots)
- [x] Summary and changes from the given architecture *(docs/report/report.pdf)*
- [x] Modules and architecture figure
- [x] Verdict design: gates, weights, thresholds, rubrics, tuning matrices, worked example
- [x] Knowledge base: sources, card counts, retrieval results
- [x] Fine-tuning: data, settings, comparison table, case where it did not help
- [x] AgenticOps results
- [x] Platform: pipeline, Kubernetes design, how requests and limits were measured
- [x] Known limits and next steps

### Screenshots (one-line captions)
- [x] Protected `main` and a pull request with required checks *(`docs/screenshots/01`, `02`, `13`)*
- [x] The merge-conflict pull request *(`docs/screenshots/03`, `04`)*
- [x] A green and a failing GitHub Actions run *(`docs/screenshots/05`, `06`)*
- [x] A green and a failing Jenkins run *(`docs/screenshots/40`-`44`)*
- [x] All pods running *(`docs/screenshots/45`, k8s e2e job on the GitHub runner)*
- [x] A rollout and a rollback *(`docs/screenshots/47`, `scripts/k8s_rollout_check.sh`)*
- [x] The NetworkPolicy test *(`docs/screenshots/46`)*
- [x] Interface: profile, Discover results, verdict card, challenge, what-if version 2, INSUFFICIENT EVIDENCE *(`docs/screenshots/21`-`35`)*
- [x] A trace, the dashboard and a drift report *(`docs/screenshots/22-…-5-trace`, `27`, `28`)*
- [x] Retrieval result and fine-tuning comparison *(`docs/screenshots/09`, `10`)*

### Documents
- [x] AI-usage log complete (the "what we changed / why" columns are filled in by us) *(one row per pull request; the members confirmed the entries on 2026-12-06)*
- [x] At least 3 design decision records (0001 pgvector, 0002 verdict rules, 0003 cache keys)
- [x] Contribution table signed by both members, matching the git history *(report appendix, signed 2026-12-06)*
- [x] README lets a new person start the whole system *(checked on 2026-12-05: fresh clone, `pip install -r requirements-dev.txt`, `pytest libs services` passed; `docker compose up -d` started all 15 containers; the browser-path smoke test passed every step up to Discover (register, profile, idea, Validate with budget approval, verdict, trace) and the verdict smoke test passed; Discover on the laptop with the free Groq tier was still generating after 30 minutes)*
