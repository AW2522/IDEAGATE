"""The production rules (config/verdict.yaml) on the labelled verdict set (eval/verdict):
no false GO, and every case right. A rule change that breaks this must re-run the tuning
(`python eval/verdict/evaluate.py --tune`) and say why in the config's history."""

from __future__ import annotations

import importlib.util
from types import ModuleType

from verdict_engine.config import VerdictConfig

from .conftest import REPO_ROOT


def _harness() -> ModuleType:
    path = REPO_ROOT / "eval" / "verdict" / "evaluate.py"
    spec = importlib.util.spec_from_file_location("verdict_eval", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_production_rules_give_no_false_go_on_the_labelled_set(config: VerdictConfig) -> None:
    harness = _harness()
    cases = harness.load_cases()
    expected = [c["expected"] for c in cases]
    result = harness.score(expected, harness.predict(cases, config))
    assert result["false_go"] == 0
    assert result["correct"] == result["cases"]


def test_the_labelled_set_covers_the_four_kinds_of_case() -> None:
    cases = _harness().load_cases()
    kinds = {c["category"] for c in cases}
    assert kinds == {"clear_go", "clear_no_go", "borderline", "thin_evidence"}
    assert len(cases) >= 20
