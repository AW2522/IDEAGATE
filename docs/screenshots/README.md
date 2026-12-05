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

Not here yet (need a running cluster or Jenkins): Jenkins green and failing runs; all pods running,
rollout and rollback, and the NetworkPolicy test on minikube (the same checks run in the green
k8s e2e job above); the `main` ruleset page (visible to the owner only).
