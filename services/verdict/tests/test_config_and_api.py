from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from verdict_engine.config import VerdictConfig, load_config
from verdict_engine.main import app

from .conftest import REPO_ROOT, MakeRequest

client = TestClient(app)


# -------------------------------------------------------------------------- config


def _raw_config() -> dict[str, object]:
    with (REPO_ROOT / "config" / "verdict.yaml").open(encoding="utf-8") as f:
        data: dict[str, object] = yaml.safe_load(f)
    return data


def test_repository_config_is_valid(config: VerdictConfig) -> None:
    assert config.thresholds.T_go == 70
    assert config.thresholds.T_no == 50


def test_weights_not_summing_to_100_are_rejected() -> None:
    data = _raw_config()
    data["weights"]["startup"]["risk"] = 50  # type: ignore[index]
    with pytest.raises(ValidationError, match="sum to 100"):
        VerdictConfig.model_validate(data)


def test_missing_dimension_weight_is_rejected() -> None:
    data = _raw_config()
    del data["weights"]["portfolio"]["learning"]  # type: ignore[attr-defined]
    with pytest.raises(ValidationError, match="all six dimensions"):
        VerdictConfig.model_validate(data)


def test_load_config_reads_a_file(tmp_path: Path) -> None:
    path = tmp_path / "v.yaml"
    path.write_text(yaml.safe_dump(_raw_config()), encoding="utf-8")
    assert load_config(path).version == _raw_config()["version"]


# ----------------------------------------------------------------------------- API


def test_health_and_ready() -> None:
    assert client.get("/health").json() == {"status": "ok"}
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["config_version"] == _raw_config()["version"]
    assert ready.json()["engine_version"] == "m11@v1"


def test_post_verdict_returns_a_verdict(make_request: MakeRequest) -> None:
    resp = client.post("/verdict", json=make_request().model_dump(mode="json"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["verdict"] == "GO"
    assert body["score"] == 70.5
    assert len(body["scores"]) == 6


def test_post_verdict_rejects_missing_dimension(make_request: MakeRequest) -> None:
    payload = make_request().model_dump(mode="json")
    payload["scores"] = payload["scores"][:5]
    assert client.post("/verdict", json=payload).status_code == 422


def test_post_verdict_rejects_a_model_supplied_verdict(make_request: MakeRequest) -> None:
    payload = make_request().model_dump(mode="json")
    payload["verdict"] = "GO"  # a model must never decide the verdict
    assert client.post("/verdict", json=payload).status_code == 422


def test_post_whatif_returns_next_version(make_request: MakeRequest) -> None:
    payload = {
        "base": make_request().model_dump(mode="json"),
        "score_changes": {"competition": 3.0},
    }
    resp = client.post("/whatif", json=payload)
    assert resp.status_code == 200
    assert resp.json()["version"] == 2
    assert resp.json()["score"] == 73.5
