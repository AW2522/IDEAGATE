"""Orchestrator settings from environment variables (the `app-config` ConfigMap on k8s)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from ideagate_common.tracing import BudgetLimits

from .runner import RetryPolicy
from .workflows import OrchestratorSettings


@dataclass(frozen=True)
class Settings:
    profiles_url: str
    verdict_url: str
    traces_url: str
    scouts_url: str  # empty: Discover uses stub scouts (M4 not deployed)
    kb_url: str  # empty: Validate uses the stub retriever (M6 not deployed)
    scorers_url: str  # empty: Validate uses stub scorers (M9 not deployed)
    analyst_url: str  # empty: stub niche analyst (M7 not deployed)
    generator_url: str  # empty: stub generator (M8 not deployed)
    critic_url: str  # empty: stub critic and no input rail (M12 not deployed)
    rubrics_version: str  # rubric set of the M9 scorers (rubrics/set.yaml)
    upstream_timeout_seconds: float
    orchestrator: OrchestratorSettings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    env = os.environ.get
    return Settings(
        profiles_url=env("PROFILES_URL", "http://profiles:8000"),
        verdict_url=env("VERDICT_URL", "http://verdict:8000"),
        traces_url=env("TRACES_URL", "http://traces:8000"),
        scouts_url=env("SCOUTS_URL", ""),
        kb_url=env("KB_URL", ""),
        scorers_url=env("SCORERS_URL", ""),
        analyst_url=env("ANALYST_URL", ""),
        generator_url=env("GENERATOR_URL", ""),
        critic_url=env("CRITIC_URL", ""),
        rubrics_version=env("RUBRICS_VERSION", "r1"),
        upstream_timeout_seconds=float(env("UPSTREAM_TIMEOUT_SECONDS", "10")),
        orchestrator=OrchestratorSettings(
            # Per-run budget; a user may ask for less, and must approve going over it.
            limits=BudgetLimits(
                max_steps=int(env("RUN_MAX_STEPS", "40")),
                max_tokens=int(env("RUN_MAX_TOKENS", "20000")),
                max_cost_usd=float(env("RUN_MAX_COST_USD", "0.50")),
                max_pages=int(env("RUN_MAX_PAGES", "40")),
            ),
            policy=RetryPolicy(
                timeout_s=float(env("AGENT_TIMEOUT_SECONDS", "30")),
                retries=int(env("AGENT_RETRIES", "2")),
                backoff_s=float(env("AGENT_BACKOFF_SECONDS", "0.5")),
            ),
            approval_timeout_s=float(env("APPROVAL_TIMEOUT_SECONDS", "3600")),
        ),
    )
