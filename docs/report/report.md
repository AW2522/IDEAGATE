---
title: "IdeaGate: an idea generator with an evidence-backed Go / No-Go verdict"
subtitle: "CS4032 Software Construction and Development, semester project report"
authors: "Muhammad Abdul Wadood (AW2522), Jehangir Ahmed (jehangirahmed871-create)"
date: "December 2026"
---

# 1. Summary and changes from the given architecture

IdeaGate helps a student choose a project. A student signs up and saves a profile (skills,
hours per week, team size, goal). The system then either **discovers** new ideas from public
sources or **validates** the student's own idea, and returns a verdict: **GO, PIVOT, NO-GO or
INSUFFICIENT_EVIDENCE**. Every verdict shows the six dimension scores, the evidence quotes they
cite, the gates that passed or failed, how stable the verdict is when the weights move, and what
would turn it into a GO.

The central design rule of the brief is kept everywhere: **language models never decide.** Agents
produce scores, and every score must cite evidence ids from the knowledge base or abstain. The
verdict is computed by plain, unit-tested code (M11) from rules in a ConfigMap.

What was built (all 14 modules of the brief, each its own service and Docker image):

| | |
|---|---|
| Code | 14 services, 1 shared library, 1 React UI; 346 Python tests and 3 UI test files; mypy `--strict` and ruff clean |
| Data | 5,605 raw items from Hacker News, GitHub and Y Combinator → 5,525 idea cards, 6,501 chunks, 80 duplicates |
| Delivery | 17 pull requests, GitHub Actions (lint, types, tests, Trivy scans, UI tests, retrieval gate, manifest checks, a full Kubernetes cluster per PR), SonarCloud, Jenkins delivery to minikube with rollback and a nightly evaluation |
| Decisions | 14 architecture decision records in `docs/decisions/` |

**Changes from the given architecture**, each with its reason (details in the named ADR):

1. **Postgres with pgvector is the single database and the vector store** (ADR 0001). A separate
   vector database would be another stateful service on a laptop with 7.6 GB of RAM; pgvector
   gives HNSW search, full-text search and transactions in the database we already run.
2. **M12 also hosts the input rail.** The prompt-injection screen for user text and the claim
   checker share one pattern list in the common library, so M5 (fetched pages) and M12 (user
   input) block the same attacks (ADR 0011).
3. **M10 is two containers in one pod:** llama.cpp serves the fine-tuned GGUF model on localhost,
   and the M9 scorer image in a "model" role provides `POST /score`, so prompt building, JSON
   validation and the evidence check are the same code for the hosted and the local model
   (ADR 0013).
4. **A second test cluster in CI.** Besides minikube on the laptop (Jenkins target), every pull
   request deploys the whole system to a throw-away kind cluster on the GitHub runner, because
   the laptop cannot run every module at once (ADR 0014).
5. **The hosted model is Groq** (OpenAI-compatible, `openai/gpt-oss-20b`), chosen for its free
   tier. Switching provider is a change of two settings.
6. **The Ingress routes to the UI's nginx**, which serves the pages and proxies `/api/*` to the
   gateway, so the gateway stays the only API entry and keeps its JWT check and rate limits.

# 2. Modules and architecture

![IdeaGate architecture: every box is a module and its own Deployment](architecture.svg)

| Module | Service | What it does |
|---|---|---|
| M1 | `gateway`, `ui` | The only public API (JWT, Redis rate limits, error mapping); React UI: profile, Validate with live progress, Discover, verdict card, what-if, challenge, history, compare |
| M2 | `profiles` | Users, profiles, ideas with versions, verdicts, verdict cache (key = idea, profile, rubric, weights and engine versions; ADR 0003), the one Alembic migration history |
| M3 | `orchestrator` | Validate and Discover as hand-written state machines (ADR 0005): parallel agents, timeouts, retries with backoff, budget stop with user approval, what-if and challenge re-run only the changed steps |
| M4 | `scouts` | Query plans per source; CronJobs (HN every 6 h, GitHub daily, YC weekly) write `raw_items` |
| M5 | `tools` | The only pod allowed on the internet: allow-list, robots.txt, rate limits and cache in Redis, sanitiser for fetched text |
| M6i, M6 | `kb` | Ingestion into idea cards and chunks with local ONNX embeddings; hybrid search (vector + full text, RRF, cross-encoder rerank) returning citable evidence ids |
| M7 | `analyst` | k-means niches on card embeddings, names, monthly series, rising / flat / saturated, demand-vs-supply gaps (ADR 0009) |
| M8 | `generator` | Gap Analyst → Ideator → Skeptic → M12 debate; Discover validates and ranks the survivors |
| M9 | `scorers` | Six rubric scorers: features computed by code plus one model call per dimension, evidence ids or abstain; clarifying questions for a new idea, only those whose answer changes a computed feature (U5) |
| M10, M10t | `model`, `finetune/` | Fine-tuned Qwen2.5-1.5B (QLoRA, GGUF) behind `/score`; M9 falls back to the hosted model |
| M11 | `verdict` | Pure verdict engine: gates, weighted score, confidence, thresholds, sensitivity, what-if |
| M12 | `critic` | Claim check of objections and challenges; input rail against prompt injection |
| M13 | `traces` | One trace record per step (JSON lines on a volume + index in Postgres), dashboard, replay, drift |
| M14 | `k8s/`, CI | Kubernetes manifests, GitHub Actions, Jenkins, Ingress, NetworkPolicy |

**A Validate run** (state machine `checking_cache → retrieving → scoring → critiquing → deciding`):
M3 asks M2's cache; on a miss the M12 rail screens the idea text, M6 retrieves evidence, the six
M9 scorers and the effort estimator run in parallel, M12 checks objections, M11 decides, and M2
stores the verdict and the cache entry. Every step is a trace record in M13 with tokens, cost,
latency, retries and errors. If the planned usage would exceed the run budget, the run pauses in
`needs_approval` and the UI asks the student.

# 3. Verdict design

The verdict engine (M11) is the only place a verdict is made. It is pure code with its rules in
`config/verdict.yaml` (a ConfigMap), version `w2` (the brief's starting values `w1`, tuned below).

**Gates**, checked in order; the first failure decides:

1. **Evidence:** at least 3 sources on at least 2 platforms, and no dimension abstained, else
   INSUFFICIENT_EVIDENCE. The card lists the missing dimensions (user story U10).
2. **Feasibility:** the estimated hours must fit the student's hours until the deadline, else NO-GO
   with "cut the scope to N hours" as a what-if.
3. **Risk:** any risk blocker the scorers report (for example personal data in a regulated domain
   without safeguards) is NO-GO and named on the card.
4. **Duplicate:** if the retrieved products already do the same thing and differentiation is
   below 3, the verdict is NO-GO.

**Weighted score.** Six dimensions scored 0–5 (demand/pain, competition, differentiation,
feasibility, risk, learning) are weighted by the student's goal and scaled to 0–100:

| goal | demand | competition | differentiation | feasibility | risk | learning |
|---|---|---|---|---|---|---|
| startup | 25 | 20 | 20 | 15 | 15 | 5 |
| portfolio | 15 | 15 | 15 | 25 | 10 | 20 |
| course project | 10 | 10 | 15 | 35 | 10 | 20 |

**Thresholds:** GO at 70 or more with no dimension below the floor (learning excluded),
NO-GO below 50, PIVOT in between (a GO score with a dimension below the floor is a PIVOT).
The overall confidence is 0.7 × the mean scorer confidence + 0.3 × min(1, sources / 5); below
the minimum the engine abstains with INSUFFICIENT_EVIDENCE instead of guessing. Floor and minimum
confidence were 1.5 and 0.5 (the brief's starting values) and are **2.0 and 0.6** after tuning.

**Challenges** (U7): an objection that M12 accepts lowers its dimension by 0.5 (at most 1.0 per
dimension) and the confidence by 0.1. **Sensitivity:** each weight is moved up and down by 20%
and the least confident score by one point, and the whole decision is re-run (14 runs, gates
included); a verdict that never changes is *stable*. **What would make this GO** tries single
changes (a dimension raised in 0.5 steps, scope cut, risk blockers removed) and lists the
smallest ones that reach GO. ADR 0002 records six rules the brief left open, for example "an
abstained dimension fails the evidence gate; a missing score is never guessed".

**Rubrics.** Each dimension has a versioned rubric in `rubrics/` (anchors 0–5 with a worked
example per level and the features the scorer receives). The rubric version, weights version and
engine version are stored in every verdict and are part of the cache key, so a changed rule never
serves an old cached verdict.

**Worked example** (Project Description 5.4; unit tests in `services/verdict/tests/test_engine.py`):
a portfolio student; scores demand 3.5, competition 2.0, differentiation 3.0, feasibility 4.0,
risk 3.5, learning 4.5; all gates pass. Weighted score
(15·3.5 + 15·2.0 + 15·3.0 + 25·4.0 + 10·3.5 + 20·4.5) / 5 = 352.5 / 5 = **70.5**, at least 70 with
no score below 1.5, so the verdict is **GO**. Sensitivity: with the feasibility weight 20% lower
(25 → 20, the others rescaled) the score is 69.9, a PIVOT, so the GO is **borderline** and the
card names that flip. What-if version 2 with competition raised to 3.0 scores **73.5**, a
**stable GO**, which is the first suggestion under "what would make this GO".

**Tuning** (Project Guide 10; `eval/verdict/`). A labelled set of 28 cases (6 clear GO, 7 clear
NO-GO, 9 borderline, 6 thin evidence) gives, for each idea, the inputs M11 receives (six scores,
evidence counts, effort, the student's profile) and the verdict a careful reviewer expects, with
the reason. `eval/verdict/evaluate.py --tune` runs the real engine on every case and searches
T_go, T_no, the floor and the minimum confidence (weights stay the brief's), preferring the fewest
**false GOs** (the costly mistake), then the fewest errors, then the smallest change.

| expected (rows) / predicted, w1 → w2 | GO | PIVOT | NO-GO | INSUFF. |
|---|---|---|---|---|
| **GO** (8) | 8 → 8 | 0 | 0 | 0 |
| **PIVOT** (7) | **1 → 0** | 6 → 7 | 0 | 0 |
| **NO-GO** (7) | 0 | 0 | 7 → 7 | 0 |
| **INSUFFICIENT_EVIDENCE** (6) | **1 → 0** | 0 | 0 | 5 → 6 |

Before: 26 of 28 right and **2 false GOs**: a note-taking app with weak demand (1.6) and a crowded
market, carried to 70.6 by feasibility and learning, passed the 1.5 floor; and a lost-and-found
board with barely confident scores (overall 0.57) was decided instead of abstaining. Raising the
floor to 2.0 and the minimum confidence to 0.6 fixes both without changing any other case: 28 of
28, **no false GO**. These final values are in the ConfigMap (`w2`; the version is part of the
verdict cache key, so no old verdict is served), and a unit test fails if a later rule change
brings a false GO back. Limits: the set is small, its expected verdicts were drafted by AI (then checked by both
members), and the values were chosen on the same set (no held-out cases).

# 4. Knowledge base

**Sources:** Hacker News (Show HN, Ask HN), GitHub (repositories by topic and stars) and
Y Combinator companies, fetched only through M5 (allow-list, robots.txt, rate limits).
5,605 raw items became **5,525 cards (YC 2,992, HN 1,842, GitHub 691) and 80 duplicates**
(same URL, or same product name with cosine similarity of at least 0.80), in **6,501 chunks** of
150 words with 30 words of overlap. 87% of cards carry a niche tag. A full rebuild takes about
8 minutes on the laptop; an incremental run with nothing new takes 3 seconds.

**Embeddings and search** (ADR 0008). `bge-small-en-v1.5` (384 dimensions) and the
`ms-marco-MiniLM-L6-v2` cross-encoder run locally with ONNX Runtime inside the kb image (no GPU,
no API key, evidence never leaves the cluster). A search takes the 50 best chunks by vector
(HNSW) and 50 by full text, fuses them with reciprocal rank fusion (k = 60), keeps the best chunk
per card and reranks the top 30. Each hit is an `EvidenceItem` with an id such as
`card_1a2b3c4d5e6f7a8b#c2` that scorers must cite.

**Retrieval results** on 24 hand-written queries with 137 relevance labels over a frozen sample
of 540 cards (`eval/retrieval/`):

| method | recall@10 | MRR@10 | nDCG@10 |
|---|---|---|---|
| keyword (full text) only | 0.44 | | |
| hybrid RRF without rerank | 0.72 | | |
| vector only | 0.78 | | |
| **hybrid + rerank (used)** | **0.87** | **0.95** | **0.84** |

These numbers are a **quality gate**: the `retrieval` job in GitHub Actions and the nightly
Jenkins evaluation Job fail if recall@10 drops below the stored baseline. CI on Linux reproduced
the laptop's numbers exactly.

**Niches (M7).** Spherical k-means on the card embeddings (k = 12 chosen by silhouette) gives 12
named niches with a 24-month series: 5 rising (for example robotics +84%, payments +77%), 5 flat
and 2 saturated, plus 4 gaps where demand signals outrun supply; M8 generates ideas for the gaps.

# 5. Fine-tuning

**Goal** (Project Guide 6): a small open model that scores in the rubric format, cites only real
evidence ids, and costs nothing per call, not a model smarter than the hosted one.

**Data.** `finetune/build_dataset.py` builds each example with M9's own prompt builder, real M6
evidence and four student profiles; hosted teacher models (Groq) draft the label under the
evidence rule (a label citing no real id is corrected once, else dropped). Split **by idea** so
no idea is in two splits: **403 training, 48 validation, 60 test** examples. The 60 test rows
were reviewed (8 labels fixed, 36 non-product rows dropped). Cards in the retrieval labelled set
are never used for training.

**Settings.** Qwen2.5-1.5B-Instruct, QLoRA with Unsloth on a free Kaggle T4: rank 16, alpha 16,
dropout 0, learning rate 2e-4 with a cosine schedule, 3 epochs, batch 2 × gradient accumulation 4,
seed 13, loss on the assistant reply only. 18.5 M of 1.56 B weights trained (1.18%). Validation
loss 0.570 → 0.535 → 0.531 over the epochs (388 s); the best epoch is kept, merged and quantised
to GGUF q4_k_m (986 MB), published as a release asset and checked by sha256 when the image builds.

**Comparison** on the test rows (local models on 2 CPU threads; the hosted model on the rows the
Groq free quota allowed, the same rows for all three):

| model | MAE | within 1 point | valid JSON | real evidence ids | median latency | cost per score |
|---|---|---|---|---|---|---|
| base Qwen2.5-1.5B, 60 rows | 2.64 | 23% | 92% | 93% | 64.4 s | $0 |
| **fine-tuned, 60 rows** | **1.82** | **43%** | **100%** | **98%** | **43.8 s** | **$0** |
| base, same 30 rows | 2.26 | 35% | 83% | 100% | 72.7 s | $0 |
| **fine-tuned, same 30 rows** | **1.33** | **60%** | **100%** | **97%** | **36.3 s** | **$0** |
| hosted gpt-oss-20b, same 30 rows | 0.68 | 86% | 100% | 82% | 0.8 s | $0.00014 |

Fine-tuning cut the mean error by about a third, made every answer valid JSON and halved the
answer length (hence faster than the base model). The 20B hosted model remains more accurate,
as expected for a model 13 times larger, but it cited invented evidence ids in 18% of its scores
against 3% for the fine-tuned model. The hosted models also drafted the labels, so the hosted row
is an optimistic reference.

**Where it did not help: the risk dimension** (error 2.89, against 1.33–1.89 for the others).
On the risk rubric 5 means *safe*; most test ideas are developer tools labelled 5. Like the base
model, the fine-tuned model gave many of them 0, for example a codebase-to-knowledge-graph tool:
*"score 0.0, confidence 0.95 … likely handles sensitive data and requires legal review"*, which
no cited card says. On the other five dimensions missing evidence means a *low* score, and with
only 67 risk rows among 403 the model carried that habit over to risk. Fixes: state the direction
of the scale in the risk prompt, add risk examples scored 5, or score risk by rules.

**Serving and fallback.** M9 calls M10's `/score` first, with a 25-second limit (M3 gives each
agent 30 s). On an error, invalid output (after one retry inside M10) or a timeout it scores with
the hosted model, counts `scorer_model_fallbacks_total` and logs it. On the laptop's 2 CPU threads
most scores take 35–44 s and fall back; on a faster node M10 answers within the limit.

# 6. AgenticOps results

* **Traces.** Every step of every run is a `TraceRecord` (agent, kind, tool, tokens, cost, latency,
  retries, model, cache hit, error) under one run id, written by a shared `Tracer` to M13 as JSON
  lines plus an index row in Postgres. Users see their own trace in the UI's M13 tab.
* **Budgets and approval.** Each run has limits on tokens, steps, pages and cost; before a step M3
  compares the planned usage with what is left and, if it would go over, pauses and asks the
  student. The tool layer has a run budget too: M3 passes the run id through M4 to M5, which
  allows each run 60 network requests and 40 MB (cache answers free) on top of its per-host
  rate limits, then refuses.
* **Registry and versions.** Rubrics (`r1`), verdict rules (`w2`) and the engine version are
  stored in every verdict and in the cache key; stub output is labelled `stub-r0`.
* **Replay.** The verdict step records the exact request it sent to M11, which holds every agent
  result. `python -m orchestrator_service.replay <run id>` sends it to M11 again and compares the
  decision: exit 0 when it matches, 1 with the differences listed (a changed rule or weight shows
  here), 2 when the run has nothing recorded (a cache hit). Tested against the real M11.
* **Dashboard.** M13's `GET /dashboard` (and `/dashboard.html`) reports, over the latest runs,
  cost per verdict, latency per agent (median and 95th percentile), cache hit rate, failed
  attempts and retries that recovered, scores from the fine-tuned versus the hosted model,
  budget approvals asked, granted and declined, and blocked injections. Services also export
  Prometheus counters on `/metrics`.
* **Drift.** After each ingestion `kb_service.drift` prints a report (also `GET /drift`): source
  freshness against each CronJob's schedule, new items per source against the previous 30 days,
  niche coverage, and the share of each verdict against the previous 30 days. On our data
  (5 December) it raised two real alerts, *GitHub: 4 new items, down from 31* and *YC: 46, down
  from 97*, because the scouts had not run since the laptop cluster was stopped on 3 December.
* **Evaluation.** The retrieval gate runs on every pull request and as a Kubernetes Job in the
  nightly Jenkins build; the fine-tuning comparison is reproducible with `finetune/evaluate.py`.
* **Behaviour tests** with recorded responses cover invalid JSON (retry, then abstain), timeouts
  and retries in the agent runner, an empty source, and a poisoned page that the M5 sanitiser
  and the M12 rail block.

# 7. Platform

**GitHub Actions** (every pull request; `main` is protected and needs the checks and a review):
lint and strict types, unit tests (with real Postgres for the knowledge base), the UI's
type-check, component tests and build, the retrieval quality gate, kubeconform on all manifests,
one Docker build and Trivy scan per image (15 images), SonarCloud, and **k8s-e2e**: a kind
cluster on the runner gets every image, the Secrets, the manifests, the smoke tests (browser
path through the UI, verdict engine, NetworkPolicy), the Ingress check and the evaluation Job.

**Jenkins** (ADR 0004, 0014) runs in a container next to minikube: checkout, build and tag every
image with the commit SHA, push to a local registry, deploy with `kubectl apply -k`, wait for the
rollouts, smoke-test, and on a failed smoke test `kubectl rollout undo` for every Deployment. A
nightly timer build runs the evaluation Job and fails on a drop below the baseline. SCM polling
replaces webhooks, which cannot reach a laptop. The whole system (14 modules, Postgres, Redis)
does not fit next to Jenkins in the laptop's 4 GB for WSL, so the screenshots of the running
cluster (all pods, NetworkPolicy test, rollout and rollback) come from the k8s-e2e job, which runs
the same manifests and scripts on a kind cluster on the GitHub runner;
`scripts/k8s_rollout_check.sh` rolls the verdict engine to version 2, then to a broken image (the
rollout stalls and the old pod keeps serving), then back with `kubectl rollout undo`.

**Docker.** One multi-stage image per module, non-root (UID 10001), base images pinned by digest,
Python dependencies hash-locked, tagged by commit SHA and scanned by Trivy; the kb image bakes in
its ONNX models and the model image its GGUF file, both checked by sha256.

**Kubernetes design** (namespace `idea-validator`, Kustomize):

* A Deployment and Service per module; StatefulSets with volumes for Postgres (pgvector) and Redis;
  a volume for the trace files; CronJobs for the three scouts, ingestion and the analyst; a Job for
  the evaluation.
* ConfigMaps for verdict weights and thresholds, budgets and rubrics; a Secret for the database
  password, the JWT secret and API keys (created by a script, never committed).
* Startup, liveness and readiness probes on every container (`/ready` checks the database, the
  loaded models or the model server); a HorizontalPodAutoscaler on the gateway (1–3 replicas at
  70% CPU); rolling updates with `maxUnavailable: 0`; `Recreate` for single-writer pods (traces,
  model).
* **NetworkPolicy** (ADR 0007): default deny, pods may talk to each other and to DNS, only `tools`
  (and the model clients of M9, M12 and M8, HTTPS to public addresses only) may leave the
  cluster; checked from inside the pods by `scripts/k8s_netpol_check.sh` in every smoke test.
* **Ingress** as the single entry point: `ideagate.local` → UI nginx → `/api` → gateway; a policy
  lets only the ingress controller reach the UI pods.

**How requests and limits were measured.** After a smoke test, `kubectl top pods` gave each pod's
real CPU and memory; requests were set near the measured idle use and limits at about twice the
measured peak. Two measurements changed the design: ONNX Runtime's memory arena kept about
860 MB per process and ran the laptop out of RAM during the first in-cluster ingestion, so it was
turned off (504 MB for the kb API, about 530 MB peak while ingesting); and the model pod measured
1.03 GiB with the model loaded, so it requests 1.1 GiB with a 1.5 GiB limit.

# 8. Known limits and next steps

* **Verdict tuning** rests on 28 cases whose expected verdicts were drafted by AI and checked by
  both members; more cases and a held-out part would make the tuned values safer.
* **Labels drafted by models.** The fine-tuning labels were drafted by models, reviewed by an AI
  second pass and then checked by both members (`docs/review/`); the retrieval relevance labels
  had the AI second pass only.
* **The local model is slow on the laptop** (35–44 s per score on 2 threads), so most scores fall
  back to the hosted model there; a GPU or a faster node would let M10 answer within the limit.
  The risk dimension needs the fixes in Section 5.
* **M3 keeps running runs in memory** (one replica); a restart loses runs in progress, though
  their traces stay in M13.
* **The free model tier** limits how much the system can run per day (8,000 tokens per minute,
  200,000 per day per model), which made Discover slow and the hosted evaluation partial.
* **Next steps:** more labelled verdict cases with a held-out part, a paid or larger model for the hosted
  role, a GPU node for M10, and replacing the retired ingress-nginx with the Gateway API.

# Appendix: contribution table

| Member | Contribution (matches the git history and the pull-request reviews) | Signature |
|---|---|---|
| Muhammad Abdul Wadood (AW2522) | Requirements, architecture and design decisions; implementation of all modules, CI/CD and Kubernetes (commits on every pull request, written with AI assistance as recorded in `docs/ai-usage-log.md`); human check of the fine-tuning test labels and the verdict cases | Abdulwadood |
| Jehangir Ahmed (jehangirahmed871-create) | Code review and approval of pull requests #1–#6, #8–#17 and #44; pull request #45 (evaluator quick path in the README); human check of the fine-tuning test labels and the verdict cases | Jehangir |

AI assistance is recorded per pull request in `docs/ai-usage-log.md`.

<h1 class="shots">Screenshots</h1>

<p>Not counted in the page limit. Taken on 5 December 2026; every file and its caption is also in <code>docs/screenshots/</code>.</p>

<h2>Protected main and a pull request with required checks</h2>
<figure class="shot"><img src="../screenshots/13-main-ruleset.png" alt="13-main-ruleset.png"><figcaption>Figure S1. The ruleset protecting main (GitHub API output): pull requests only, 1 approval, stale approvals dismissed, required checks, no bypass, no force-push or deletion</figcaption></figure>
<figure class="shot"><img src="../screenshots/01-pr11-required-checks.png" alt="01-pr11-required-checks.png"><figcaption>Figure S2. PR #11 into main: the required checks on the head commit</figcaption></figure>
<figure class="shot"><img src="../screenshots/02-pr11-checks-tab.png" alt="02-pr11-checks-tab.png"><figcaption>Figure S3. PR #11 checks tab: pr-checks, k8s e2e and SonarQube Cloud all green</figcaption></figure>

<h2>The merge-conflict pull request</h2>
<figure class="shot"><img src="../screenshots/03-merge-conflict-pr19.png" alt="03-merge-conflict-pr19.png"><figcaption>Figure S4. Merge-conflict PR #19: both PRs changed the README team table; resolved by a merge commit keeping both columns</figcaption></figure>
<figure class="shot"><img src="../screenshots/04-merge-conflict-pr19-commits.png" alt="04-merge-conflict-pr19-commits.png"><figcaption>Figure S5. PR #19 commits: the change, then the merge commit that resolved the conflict</figcaption></figure>

<h2>A green and a failing GitHub Actions run</h2>
<figure class="shot"><img src="../screenshots/05-actions-green-k8s-e2e.png" alt="05-actions-green-k8s-e2e.png"><figcaption>Figure S6. A green GitHub Actions run: k8s e2e (whole system on kind, smoke tests, NetworkPolicy, Ingress, evaluation Job, kubectl top)</figcaption></figure>
<figure class="shot"><img src="../screenshots/06-actions-failing-k8s-e2e.png" alt="06-actions-failing-k8s-e2e.png"><figcaption>Figure S7. A failing GitHub Actions run: k8s e2e before the model-file permission fix (deploy timed out)</figcaption></figure>

<h2>A green and a failing Jenkins run</h2>
<figure class="shot"><img src="../screenshots/40-jenkins-build-history.png" alt="40-jenkins-build-history.png"><figcaption>Figure S8. Jenkins job ideagate-deploy: green builds #1, #3, #4, #5 and failing builds #2, #6</figcaption></figure>
<figure class="shot"><img src="../screenshots/42-jenkins-green-build-5-console-end.png" alt="42-jenkins-green-build-5-console-end.png"><figcaption>Figure S9. Build #5 console, last 45 lines: deployed and smoke-tested, Finished: SUCCESS</figcaption></figure>
<figure class="shot"><img src="../screenshots/44-jenkins-failing-build-6-console.png" alt="44-jenkins-failing-build-6-console.png"><figcaption>Figure S10. Build #6 console: the Load into cluster stage failed because the minikube node was not running; Deploy and Smoke test were skipped and the images were not delivered</figcaption></figure>

<h2>All pods running</h2>
<figure class="shot"><img src="../screenshots/45-k8s-all-pods-running.png" alt="45-k8s-all-pods-running.png"><figcaption>Figure S11. All 16 pods running (14 modules, Postgres, Redis)</figcaption></figure>

<h2>A rollout and a rollback</h2>
<figure class="shot"><img src="../screenshots/47-k8s-rollout-and-rollback.png" alt="47-k8s-rollout-and-rollback.png"><figcaption>Figure S12. Rollout to version 2; a broken version 3 stalls while the old pod keeps serving (maxUnavailable 0); kubectl rollout undo returns to version 2</figcaption></figure>

<h2>The NetworkPolicy test</h2>
<figure class="shot"><img src="../screenshots/46-k8s-smoke-and-networkpolicy.png" alt="46-k8s-smoke-and-networkpolicy.png"><figcaption>Figure S13. End-to-end smoke tests and the NetworkPolicy test: only M5 reaches the internet, scouts are blocked and still reach M5</figcaption></figure>

<h2>Interface</h2>
<figure class="shot"><img src="../screenshots/21-ui-profile.png" alt="21-ui-profile.png"><figcaption>Figure S14. Profile: skills, hours, team, compute and goal (U1)</figcaption></figure>
<figure class="shot"><img src="../screenshots/26-ui-u5-clarifying-questions.png" alt="26-ui-u5-clarifying-questions.png"><figcaption>Figure S15. U5: clarifying questions asked only because the answer changes the result</figcaption></figure>
<figure class="shot"><img src="../screenshots/35-ui-discover-results.png" alt="35-ui-discover-results.png"><figcaption>Figure S16. Discover results: three generated ideas with their niche and gap evidence. Shown as "not validated": Discover stops waiting for its validation runs after a fixed time, and on the Groq free tier (8,000 tokens per minute) three parallel validations took longer; the runs finished afterwards (two INSUFFICIENT EVIDENCE) and their verdicts appear under My ideas</figcaption></figure>
<figure class="shot"><img src="../screenshots/22-ui-verdict-card-1-overview.png" alt="22-ui-verdict-card-1-overview.png"><figcaption>Figure S17. Verdict card (U6): verdict, gates, weighted dimensions, confidence, stability</figcaption></figure>
<figure class="shot"><img src="../screenshots/22-ui-verdict-card-2-evidence.png" alt="22-ui-verdict-card-2-evidence.png"><figcaption>Figure S18. Verdict card, Evidence tab (M6): the quotes behind the cited ids</figcaption></figure>
<figure class="shot"><img src="../screenshots/22-ui-verdict-card-3-scores.png" alt="22-ui-verdict-card-3-scores.png"><figcaption>Figure S19. Verdict card, Scores tab (M9): six scores with reasons and evidence links</figcaption></figure>
<figure class="shot"><img src="../screenshots/22-ui-verdict-card-4-critic.png" alt="22-ui-verdict-card-4-critic.png"><figcaption>Figure S20. Verdict card, Critic tab (M12)</figcaption></figure>
<figure class="shot"><img src="../screenshots/33-ui-challenge-result.png" alt="33-ui-challenge-result.png"><figcaption>Figure S21. Challenge a claim (U8): the critic rejects a claim the cited evidence does not support</figcaption></figure>
<figure class="shot"><img src="../screenshots/31-ui-whatif-version-2-result.png" alt="31-ui-whatif-version-2-result.png"><figcaption>Figure S22. What-if (U7): competition raised to 5, the engine computes version 2: GO 72.6</figcaption></figure>
<figure class="shot"><img src="../screenshots/32-ui-whatif-version-2-card.png" alt="32-ui-whatif-version-2-card.png"><figcaption>Figure S23. The version 2 verdict card</figcaption></figure>
<figure class="shot"><img src="../screenshots/23-ui-insufficient-evidence.png" alt="23-ui-insufficient-evidence.png"><figcaption>Figure S24. INSUFFICIENT EVIDENCE verdict explaining what was missing (U10)</figcaption></figure>

<h2>A trace, the dashboard and a drift report</h2>
<figure class="shot"><img src="../screenshots/22-ui-verdict-card-5-trace.png" alt="22-ui-verdict-card-5-trace.png"><figcaption>Figure S25. Verdict card, Trace tab (M13): every agent step with tokens, cost and latency</figcaption></figure>
<figure class="shot"><img src="../screenshots/27-m13-dashboard.png" alt="27-m13-dashboard.png"><figcaption>Figure S26. AgenticOps dashboard (M13): cost per verdict, latency per agent, fallbacks, approvals, blocked injections</figcaption></figure>
<figure class="shot"><img src="../screenshots/28-m6-drift-report.png" alt="28-m6-drift-report.png"><figcaption>Figure S27. Drift report after ingestion (M6): freshness, arrivals, coverage, verdict share</figcaption></figure>

<h2>Retrieval result and fine-tuning comparison</h2>
<figure class="shot"><img src="../screenshots/10-retrieval-results.png" alt="10-retrieval-results.png"><figcaption>Figure S28. Retrieval evaluation and quality gate (eval/retrieval/README.md)</figcaption></figure>
<figure class="shot"><img src="../screenshots/09-finetune-comparison.png" alt="09-finetune-comparison.png"><figcaption>Figure S29. Fine-tuning comparison: base, fine-tuned and hosted models (finetune/results/comparison.md)</figcaption></figure>
<figure class="shot"><img src="../screenshots/11-verdict-tuning-results.png" alt="11-verdict-tuning-results.png"><figcaption>Figure S30. Verdict labelled set: confusion matrix before and after tuning (eval/verdict/results.md)</figcaption></figure>
