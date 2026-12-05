"""Versioned rubric files (`rubrics/`): one file per dimension, plus `set.yaml`.

A rubric gives the model its scale: an anchor for every score 0-5 and a worked example
per level. Its version is recorded on every score ("demand_pain@v1") and the set version
("r1") on every verdict, so a changed rubric never reuses an old cached verdict.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ideagate_common.schemas import Dimension

LEVELS = range(6)


@dataclass(frozen=True)
class Rubric:
    dimension: Dimension
    version: int
    question: str
    anchors: dict[int, str]
    features: list[str]
    examples: list[dict[str, Any]]

    @property
    def tag(self) -> str:
        return f"{self.dimension.value}@v{self.version}"

    def prompt_text(self) -> str:
        lines = [f"Rubric {self.tag}: {self.question}", "Anchors (0-5, higher is better):"]
        lines += [
            f"  {level}: {self.anchors[level]}" for level in sorted(self.anchors, reverse=True)
        ]
        lines.append("Worked examples:")
        for ex in self.examples:
            lines.append(f"  level {ex['level']}: {ex['input']}")
        return "\n".join(lines)


@dataclass(frozen=True)
class RubricSet:
    version: str
    rubrics: dict[Dimension, Rubric]


def _check(raw: dict[str, Any], dimension: Dimension, path: Path) -> Rubric:
    if raw.get("dimension") != dimension.value:
        raise ValueError(f"{path.name}: dimension must be {dimension.value}")
    anchors = {int(k): str(v) for k, v in (raw.get("anchors") or {}).items()}
    if set(anchors) != set(LEVELS):
        raise ValueError(f"{path.name}: needs an anchor for every score 0-5")
    examples = list(raw.get("examples") or [])
    if {int(e["level"]) for e in examples} != set(LEVELS):
        raise ValueError(f"{path.name}: needs a worked example for every level 0-5")
    return Rubric(
        dimension=dimension,
        version=int(raw["version"]),
        question=str(raw["question"]),
        anchors=anchors,
        features=[str(f) for f in raw.get("features") or []],
        examples=examples,
    )


def default_dir() -> Path:
    configured = os.environ.get("RUBRICS_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "rubrics"


def load_rubrics(directory: Path | None = None) -> RubricSet:
    """Load and check the whole set; a missing or incomplete rubric fails at start-up."""
    base = directory or default_dir()
    index = yaml.safe_load((base / "set.yaml").read_text(encoding="utf-8"))
    files: dict[str, str] = index["dimensions"]
    rubrics = {}
    for dimension in Dimension:
        if dimension.value not in files:
            raise ValueError(f"set.yaml: no rubric for {dimension.value}")
        path = base / Path(files[dimension.value]).name  # file names only, no paths
        rubrics[dimension] = _check(
            yaml.safe_load(path.read_text(encoding="utf-8")), dimension, path
        )
    return RubricSet(version=str(index["version"]), rubrics=rubrics)
