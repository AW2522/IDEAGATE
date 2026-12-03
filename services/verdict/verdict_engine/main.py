"""HTTP API for the Verdict Engine (M11): POST /verdict, POST /whatif, /health, /ready."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException

from ideagate_common.schemas import Verdict, VerdictRequest, WhatIfRequest

from .config import VerdictConfig, load_config
from .engine import ENGINE_VERSION, apply_what_if, evaluate

app = FastAPI(title="IdeaGate M11 Verdict Engine", version=ENGINE_VERSION)


def config_path() -> Path:
    """In a container the path comes from VERDICT_CONFIG (a mounted ConfigMap).
    Locally it falls back to the repository's config/verdict.yaml."""
    env = os.environ.get("VERDICT_CONFIG")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "config" / "verdict.yaml"


@lru_cache(maxsize=1)
def get_config() -> VerdictConfig:
    return load_config(config_path())


@app.get("/health")
def health() -> dict[str, str]:
    """Process is alive."""
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    """Can serve now: the rules file loads and is valid."""
    try:
        config = get_config()
    except Exception as exc:  # any load/validation problem means not ready
        raise HTTPException(status_code=503, detail=f"config not loaded: {exc}") from exc
    # The orchestrator (M3) reads both versions to build the verdict cache key.
    return {"status": "ready", "config_version": config.version, "engine_version": ENGINE_VERSION}


@app.post("/verdict")
def verdict(request: VerdictRequest) -> Verdict:
    return evaluate(request, get_config())


@app.post("/whatif")
def whatif(request: WhatIfRequest) -> Verdict:
    return apply_what_if(request, get_config())
