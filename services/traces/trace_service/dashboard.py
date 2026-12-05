"""M13 dashboard: what the recent runs cost, how long each agent took, and how often the
safety nets (cache, retries, model fallback, budget approval, input rail) were used.

Everything is computed from M13's own data (the run index and the step files), so the
numbers match the traces a user can open. Live counters are also on each service's
/metrics (for example `scorer_model_fallbacks_total` on M9) for Prometheus.
"""

from __future__ import annotations

import html
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from ideagate_common.schemas import TraceRecord

M10_MODEL_PREFIX = "scorer-lora"


def _percentile(values: Sequence[int], share: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(share * (len(ordered) - 1))))]


def summarise(
    runs: Sequence[Mapping[str, Any]], steps: Mapping[str, Sequence[TraceRecord]]
) -> dict[str, Any]:
    by_workflow = Counter(f"{r['workflow']}:{r['status']}" for r in runs)
    verdict_costs = [
        float(r["cost_usd"]) for r in runs if r["workflow"] == "validate" and r["status"] == "done"
    ]
    latencies: dict[str, list[int]] = defaultdict(list)
    cache = Counter[str]()
    attempts_failed = recovered = blocked = 0
    approvals = Counter[str]()
    models = Counter[str]()
    for run_steps in steps.values():
        for s in run_steps:
            if s.kind != "decision" and s.agent != "orchestrator":
                latencies[s.agent].append(s.latency_ms)
            if s.tool == "m2.cache":
                cache["hit" if s.cache_hit else "miss"] += 1
            if s.error:
                attempts_failed += 1
            elif s.retries:
                recovered += 1  # succeeded on a retry: the fallback worked
            if s.agent == "guard" and s.output.startswith("blocked"):
                blocked += 1
            if s.kind == "decision":
                if s.output.startswith("needs_approval"):
                    approvals["asked"] += 1
                elif "user approved" in s.output:
                    approvals["approved"] += 1
                elif "user declined" in s.output:
                    approvals["declined"] += 1
            if s.agent.startswith("scorer.") and s.model and not s.error:
                models["fine_tuned" if s.model.startswith(M10_MODEL_PREFIX) else "hosted"] += 1
    lookups = cache["hit"] + cache["miss"]
    scored = models["fine_tuned"] + models["hosted"]
    return {
        "runs": len(runs),
        "runs_by_workflow_and_status": dict(sorted(by_workflow.items())),
        "cost_per_verdict_usd": round(statistics.mean(verdict_costs), 6) if verdict_costs else None,
        "latency_ms_per_agent": {
            agent: {
                "calls": len(values),
                "median": int(statistics.median(values)),
                "p95": _percentile(values, 0.95),
            }
            for agent, values in sorted(latencies.items())
        },
        "cache_hit_rate": round(cache["hit"] / lookups, 3) if lookups else None,
        "fallbacks": {
            "failed_attempts": attempts_failed,
            "recovered_by_retry": recovered,
            "scores_from_fine_tuned_model": models["fine_tuned"],
            "scores_from_hosted_model": models["hosted"],
            "hosted_share": round(models["hosted"] / scored, 3) if scored else None,
        },
        "approvals": {k: approvals[k] for k in ("asked", "approved", "declined")},
        "blocked_injections": blocked,
    }


def render_html(summary: Mapping[str, Any]) -> str:
    """A plain page for people: one table per section, no scripts."""

    def table(rows: Sequence[tuple[str, Any]]) -> str:
        cells = "".join(
            f"<tr><th>{html.escape(str(k))}</th><td>{html.escape(str(v))}</td></tr>"
            for k, v in rows
        )
        return f"<table>{cells}</table>"

    agents = summary["latency_ms_per_agent"]
    agent_rows = "".join(
        f"<tr><th>{html.escape(a)}</th><td>{v['calls']}</td><td>{v['median']}</td>"
        f"<td>{v['p95']}</td></tr>"
        for a, v in agents.items()
    )
    overview = [
        ("runs", summary["runs"]),
        ("cost per verdict (US$)", summary["cost_per_verdict_usd"]),
        ("cache hit rate", summary["cache_hit_rate"]),
        ("blocked injections", summary["blocked_injections"]),
    ]
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>IdeaGate M13 dashboard</title>"
        "<style>body{font-family:system-ui,sans-serif;margin:2rem;color:#222}"
        "table{border-collapse:collapse;margin:0 0 1.5rem}th,td{border:1px solid #ccc;"
        "padding:.3rem .7rem;text-align:left}td{text-align:right}</style></head><body>"
        "<h1>IdeaGate: AgenticOps dashboard</h1>"
        f"<h2>Overview</h2>{table(overview)}"
        f"<h2>Runs</h2>{table(list(summary['runs_by_workflow_and_status'].items()))}"
        "<h2>Latency per agent (ms)</h2><table><tr><th>agent</th><th>calls</th>"
        f"<th>median</th><th>p95</th></tr>{agent_rows}</table>"
        f"<h2>Fallbacks</h2>{table(list(summary['fallbacks'].items()))}"
        f"<h2>Budget approvals</h2>{table(list(summary['approvals'].items()))}"
        "</body></html>"
    )
