# Screenshots

Taken on 2026-12-05 with Microsoft Edge driven by Playwright (full page). GitHub pages are the
public, signed-out view; the app pages are the local Docker Compose stack, signed in as an
end-to-end test user, showing verdicts saved by earlier runs.

| File | Caption |
|---|---|
| `01-pr11-required-checks.png` | PR #11 into `main`: the required checks on the head commit |
| `02-pr11-checks-tab.png` | PR #11 checks tab: pr-checks, k8s e2e and SonarQube Cloud all green |
| `03-merge-conflict-pr19.png` | Merge-conflict PR #19: both PRs changed the README team table; resolved by a merge commit keeping both columns |
| `04-merge-conflict-pr19-commits.png` | PR #19 commits: the change, then the merge commit that resolved the conflict |
| `05-actions-green-k8s-e2e.png` | A green GitHub Actions run: k8s e2e (whole system on kind, smoke tests, NetworkPolicy, Ingress, evaluation Job, `kubectl top`) |
| `06-actions-failing-k8s-e2e.png` | A failing GitHub Actions run: k8s e2e before the model-file permission fix (deploy timed out) |
| `07-actions-list.png` | GitHub Actions history of the repository |
| `08-issues-linked-to-prs.png` | One issue per task, each linked to its pull request |
| `09-finetune-comparison.png` | Fine-tuning comparison: base, fine-tuned and hosted models (`finetune/results/comparison.md`) |
| `10-retrieval-results.png` | Retrieval evaluation and quality gate (`eval/retrieval/README.md`) |
| `11-verdict-tuning-results.png` | Verdict labelled set: confusion matrix before and after tuning (`eval/verdict/results.md`) |
| `12-pull-requests.png` | All pull requests of the project |
| `13-main-ruleset.png` | The ruleset protecting `main` (GitHub API output): pull requests only, 1 approval, stale approvals dismissed, required checks, no bypass, no force-push or deletion |
| `20-ui-login.png` | Sign in |
| `21-ui-profile.png` | Profile: skills, hours, team, compute and goal (U1) |
| `22-ui-verdict-card-1-overview.png` | Verdict card (U6): verdict, gates, weighted dimensions, confidence, stability |
| `22-ui-verdict-card-2-evidence.png` | Verdict card, Evidence tab (M6): the quotes behind the cited ids |
| `22-ui-verdict-card-3-scores.png` | Verdict card, Scores tab (M9): six scores with reasons and evidence links |
| `22-ui-verdict-card-4-critic.png` | Verdict card, Critic tab (M12) |
| `22-ui-verdict-card-5-trace.png` | Verdict card, Trace tab (M13): every agent step with tokens, cost and latency |
| `23-ui-insufficient-evidence.png` | INSUFFICIENT EVIDENCE verdict explaining what was missing (U10) |
| `24-ui-history.png` | History: ideas, versions and their verdicts (U9) |
| `25-ui-compare.png` | Compare two ideas on all six dimensions (U9) |
| `26-ui-u5-clarifying-questions.png` | U5: clarifying questions asked only because the answer changes the result |
| `27-m13-dashboard.png` | AgenticOps dashboard (M13): cost per verdict, latency per agent, fallbacks, approvals, blocked injections |
| `28-m6-drift-report.png` | Drift report after ingestion (M6): freshness, arrivals, coverage, verdict share |
| `29-ui-live-run-progress.png` | Watching the agents work live during a Validate run (U3) |
| `30-ui-new-verdict.png` | A new verdict with rules w2: PIVOT 62.7, competition under the 2.0 floor, what would make it GO |
| `31-ui-whatif-version-2-result.png` | What-if (U7): competition raised to 5, the engine computes version 2: GO 72.6 |
| `32-ui-whatif-version-2-card.png` | The version 2 verdict card |
| `33-ui-challenge-result.png` | Challenge a claim (U8): the critic rejects a claim the cited evidence does not support |
| `34-ui-discover-running.png` | Discover (U2) running: scouts, gaps, debate, validate |
| `35-ui-discover-results.png` | Discover results: three generated ideas with their niche and gap evidence. Shown as "not validated": Discover stops waiting for its validation runs after a fixed time, and on the Groq free tier (8,000 tokens per minute) three parallel validations took longer; the runs finished afterwards (two INSUFFICIENT EVIDENCE) and their verdicts appear under My ideas |

Screenshots 29-35 are live runs with the hosted model (Groq `openai/gpt-oss-20b`).

Terminal and Jenkins evidence (40-47), taken the same evening:

| File | Caption |
|---|---|
| `40-jenkins-build-history.png` | Jenkins job `ideagate-deploy`: green builds #1, #3, #4, #5 and failing builds #2, #6 |
| `41-jenkins-green-build-5.png` | Green Jenkins build #5 (commit 6901027) |
| `42-jenkins-green-build-5-console-end.png` | Build #5 console, last 45 lines: deployed and smoke-tested, `Finished: SUCCESS` |
| `43-jenkins-failing-build-6.png` | Failing Jenkins build #6 (commit b8648c5) |
| `44-jenkins-failing-build-6-console.png` | Build #6 console: the `Load into cluster` stage failed because the minikube node was not running; Deploy and Smoke test were skipped and the images were not delivered |
| `45-k8s-all-pods-running.png` | All 16 pods running (14 modules, Postgres, Redis) |
| `46-k8s-smoke-and-networkpolicy.png` | End-to-end smoke tests and the NetworkPolicy test: only M5 reaches the internet, scouts are blocked and still reach M5 |
| `47-k8s-rollout-and-rollback.png` | Rollout to version 2; a broken version 3 stalls while the old pod keeps serving (maxUnavailable 0); `kubectl rollout undo` returns to version 2 |

Jenkins (40-44) is the local Jenkins container from `ci/jenkins/`; the builds ran on 2 and 3 Dec,
the screenshots were taken on 5 Dec. 42 and 44 are the build's own console text rendered as an
image (the web console shows the start of the log, not the result).

45-47 come from the k8s e2e job of PR #44 (GitHub Actions run 47554546158): the same manifests
and scripts as minikube, on a kind cluster on the GitHub runner, because the laptop (8 GB RAM, 4 GB
for WSL) cannot hold all 14 services: the local minikube API server stopped during the deploy on
5 Dec. They are the job's log lines rendered as images, with the timestamps removed.
