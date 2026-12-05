"""The M5 rules file (config/tools.yaml): allow-listed hosts and their limits."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class HostRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rate_per_minute: int = Field(ge=1)
    rate_per_minute_with_token: int | None = Field(default=None, ge=1)
    token_env: str | None = None
    cache_ttl_seconds: int = Field(ge=0)
    max_bytes: int = Field(ge=1)
    timeout_seconds: float = Field(gt=0)
    retries: int = Field(ge=0, le=10)

    def token(self) -> str | None:
        """The API token for this host, from the environment (a k8s Secret), if any."""
        return (os.environ.get(self.token_env) or None) if self.token_env else None

    def rate(self) -> int:
        if self.token() and self.rate_per_minute_with_token:
            return self.rate_per_minute_with_token
        return self.rate_per_minute


class RunBudget(BaseModel):
    """What one run (a caller's X-Run-Id) may spend in M5: network requests and bytes."""

    model_config = ConfigDict(extra="forbid")

    max_requests: int = Field(default=60, ge=1)
    max_bytes: int = Field(default=40_000_000, ge=1)
    ttl_seconds: int = Field(default=3600, ge=60)


class ToolsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    hosts: dict[str, HostRules]
    run_budget: RunBudget = RunBudget()

    def rules_for(self, host: str) -> HostRules | None:
        """None means the host is not on the allow-list."""
        return self.hosts.get(host.lower())


def load_config(path: Path) -> ToolsConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    defaults = raw["defaults"]
    hosts = {
        host.lower(): HostRules(**{**defaults, **(overrides or {})})
        for host, overrides in raw["domains"].items()
    }
    return ToolsConfig(
        version=str(raw["version"]), hosts=hosts, run_budget=RunBudget(**raw.get("run_budget", {}))
    )


def config_path() -> Path:
    """TOOLS_CONFIG in a container (mounted ConfigMap); the repository file locally."""
    env = os.environ.get("TOOLS_CONFIG")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "config" / "tools.yaml"


@lru_cache(maxsize=1)
def get_config() -> ToolsConfig:
    return load_config(config_path())
