"""Verdict evaluation (Project Guide 10): the labelled set, the confusion matrix, the tuning.

    python eval/verdict/evaluate.py                  # matrix for config/verdict.yaml
    python eval/verdict/evaluate.py --tune           # + search thresholds, write results.md

Every case in cases.json is sent through the real Verdict Engine (M11, in process). The
search tries thresholds, the floor and the minimum confidence (the weights stay the brief's)
and keeps the setting with the fewest false GOs, then the fewest errors, then the smallest
change from the current values: a GO the student should not have got is the costly mistake.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "libs" / "common"))
sys.path.insert(0, str(ROOT / "services" / "verdict"))

from ideagate_common.schemas import Dimension, VerdictRequest  # noqa: E402
from verdict_engine.config import VerdictConfig, load_config  # noqa: E402
from verdict_engine.engine import evaluate  # noqa: E402

HERE = Path(__file__).resolve().parent
LABELS = ["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]
GRID = {
    "T_go": [65.0, 70.0, 75.0],
    "T_no": [45.0, 50.0, 55.0],
    "floor": [1.5, 2.0, 2.5],
    "min_confidence": [0.5, 0.6],
}


def load_cases(path: Path = HERE / "cases.json") -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = []
    for raw in data["cases"]:
        case = {**data["defaults"], **raw}
        case["profile"] = data["profiles"][raw["profile"]]
        cases.append(case)
    return cases


def request_for(case: dict[str, Any]) -> VerdictRequest:
    abstained = set(case.get("abstained", []))
    scores = [
        {
            "dimension": dim.value,
            "score": case["scores"][dim.value],
            "confidence": 0.0 if dim.value in abstained else case["confidence"],
            "evidence_ids": [] if dim.value in abstained else [f"card_{case['id'][:4]}x#c0"],
            "abstained": dim.value in abstained,
            "rubric_version": f"{dim.value}@v1",
            "model": "labelled-set",
        }
        for dim in Dimension
    ]
    return VerdictRequest.model_validate(
        {
            "idea_id": "idea_" + case["id"],
            "run_id": "run_" + case["id"],
            "profile": {"user_id": "u_eval", **case["profile"]},
            "scores": scores,
            "n_sources": case["n_sources"],
            "n_platforms": case["n_platforms"],
            "estimated_hours": case["estimated_hours"],
            "risk_blockers": case["risk_blockers"],
            "duplicate_of": case["duplicate_of"],
        }
    )


def predict(cases: list[dict[str, Any]], config: VerdictConfig) -> list[str]:
    return [str(evaluate(request_for(c), config).verdict.value) for c in cases]


def matrix(expected: list[str], predicted: list[str]) -> dict[str, dict[str, int]]:
    counts = Counter(zip(expected, predicted, strict=True))
    return {e: {p: counts[(e, p)] for p in LABELS} for e in LABELS}


def score(expected: list[str], predicted: list[str]) -> dict[str, int]:
    pairs = list(zip(expected, predicted, strict=True))
    return {
        "cases": len(pairs),
        "correct": sum(e == p for e, p in pairs),
        "false_go": sum(p == "GO" and e != "GO" for e, p in pairs),
    }


def with_values(config: VerdictConfig, values: dict[str, float]) -> VerdictConfig:
    thresholds = config.thresholds.model_copy(
        update={k: values[k] for k in ("T_go", "T_no", "floor")}
    )
    return config.model_copy(
        update={"thresholds": thresholds, "min_confidence": values["min_confidence"]}
    )


def current_values(config: VerdictConfig) -> dict[str, float]:
    t = config.thresholds
    return {
        "T_go": t.T_go,
        "T_no": t.T_no,
        "floor": t.floor,
        "min_confidence": config.min_confidence,
    }


def tune(cases: list[dict[str, Any]], config: VerdictConfig) -> tuple[dict[str, float], list[str]]:
    expected = [c["expected"] for c in cases]
    now = current_values(config)
    best: tuple[tuple[float, ...], dict[str, float], list[str]] | None = None
    for combo in itertools.product(*GRID.values()):
        values = dict(zip(GRID, combo, strict=True))
        if values["T_no"] >= values["T_go"]:
            continue
        predicted = predict(cases, with_values(config, values))
        s = score(expected, predicted)
        change = sum(abs(values[k] - now[k]) / (max(GRID[k]) - min(GRID[k])) for k in GRID)
        key = (s["false_go"], s["cases"] - s["correct"], change)
        if best is None or key < best[0]:
            best = (key, values, predicted)
    assert best is not None
    return best[1], best[2]


def markdown_matrix(m: dict[str, dict[str, int]]) -> list[str]:
    short = {"INSUFFICIENT_EVIDENCE": "INSUFF."}
    head = "| expected \\ predicted | " + " | ".join(short.get(p, p) for p in LABELS) + " |"
    lines = [head, "|---|" + "---|" * len(LABELS)]
    for e in LABELS:
        lines.append(
            f"| **{short.get(e, e)}** | " + " | ".join(str(m[e][p]) for p in LABELS) + " |"
        )
    return lines


def report(cases: list[dict[str, Any]], config: VerdictConfig, do_tune: bool) -> str:
    expected = [c["expected"] for c in cases]
    before = predict(cases, config)
    s0 = score(expected, before)
    out = [
        "# Verdict evaluation on the labelled set",
        "",
        f"{len(cases)} cases: "
        + ", ".join(
            f"{n} {k.replace('_', ' ')}" for k, n in Counter(c["category"] for c in cases).items()
        )
        + ". Generated by `eval/verdict/evaluate.py --tune`.",
        "",
        f"## Before tuning (`config/verdict.yaml` {config.version}: "
        + ", ".join(f"{k} {v:g}" for k, v in current_values(config).items())
        + ")",
        "",
        *markdown_matrix(matrix(expected, before)),
        "",
        f"Correct {s0['correct']} of {s0['cases']}; **false GO: {s0['false_go']}**.",
        "",
    ]
    final = before
    if do_tune:
        values, after = tune(cases, config)
        s1 = score(expected, after)
        out += [
            "## After tuning (" + ", ".join(f"{k} {v:g}" for k, v in values.items()) + ")",
            "",
            *markdown_matrix(matrix(expected, after)),
            "",
            f"Correct {s1['correct']} of {s1['cases']}; **false GO: {s1['false_go']}**.",
            "",
        ]
        final = after
    misses = [
        f"| {c['id']} | {c['idea']} | {c['expected']} | {p} | {c['why']} |"
        for c, p in zip(cases, final, strict=True)
        if p != c["expected"]
    ]
    if misses:
        out += [
            "## Cases the final setting still gets wrong",
            "",
            "| case | idea | expected | predicted | reviewer's reason |",
            "|---|---|---|---|---|",
            *misses,
            "",
        ]
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "verdict.yaml")
    parser.add_argument("--tune", action="store_true", help="search and write results.md")
    args = parser.parse_args()
    text = report(load_cases(), load_config(args.config), args.tune)
    print(text)
    if args.tune:
        (HERE / "results.md").write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
