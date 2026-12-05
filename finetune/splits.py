"""M10t step 2: check the draft labels, then write the train / val / test files.

    python finetune/splits.py show [--split test]   # compact view of rows for checking
    python finetune/splits.py export                # applies review.json, writes the 3 files

Why a review file: the teacher model's labels are drafts. A reviewer reads each test row (idea,
features, cited quotes, label) and records a decision in finetune/data/review.json:
    {"<row id>": {"status": "ok" | "fixed" | "dropped", "score": 2.5, "evidence_ids": [...],
                  "reason": "...", "note": "why", "by": "<reviewer>"}}
"fixed" replaces the given fields; "dropped" removes a row that cannot be labelled well.
The test set holds only reviewed rows: it is the answer key the three models are measured on.

Splits: test = the ideas set aside by build_dataset.py (20%, by idea). From the training ideas,
10% of ideas become val (loss watched during training). Nothing of an idea crosses a split.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent / "data"
EXAMPLES = DATA / "examples.jsonl"
REVIEW = DATA / "review.json"
VAL_SHARE = 0.1
SEED = 13


def load() -> list[dict[str, Any]]:
    return [json.loads(line) for line in EXAMPLES.read_text(encoding="utf-8").splitlines()]


def reviews() -> dict[str, dict[str, Any]]:
    return json.loads(REVIEW.read_text(encoding="utf-8")) if REVIEW.exists() else {}


def final_label(row: dict[str, Any], review: dict[str, Any] | None) -> dict[str, Any] | None:
    """The label after review; None when the reviewer dropped the row."""
    label = dict(row["label"])
    if review is None:
        return label
    if review["status"] == "dropped":
        return None
    if review["status"] == "fixed":
        for key in ("score", "confidence", "evidence_ids", "reason", "abstain"):
            if key in review:
                label[key] = review[key]
    return label


MAX_REASON = 300


def tidy_reason(reason: str) -> str:
    """At most MAX_REASON characters, ending on a whole sentence (or word), never mid-word:
    a training target that stops mid-sentence teaches the model to do the same."""
    reason = " ".join(reason.split())
    if len(reason) < MAX_REASON:  # exactly MAX_REASON: may have been cut by an older build
        return reason
    cut = reason[:MAX_REASON]
    end = cut.rfind(". ")
    if end >= MAX_REASON // 2:
        return cut[: end + 1]
    return cut[: cut.rfind(" ")].rstrip(",;:") + "."


def answer_text(label: dict[str, Any]) -> str:
    """The assistant reply exactly as M9's parser expects it: one compact JSON object."""
    keys = ("score", "confidence", "evidence_ids", "reason", "abstain")
    out = {k: label[k] for k in keys}
    out["reason"] = tidy_reason(out["reason"])
    return json.dumps(out, ensure_ascii=False)


def show(split: str) -> None:
    for row in load():
        if row["split"] != split:
            continue
        user = row["messages"][1]["content"]
        idea = user.split("\n", 1)[0][6:160]
        student = user.split("STUDENT: ", 1)[1].split("\n", 1)[0]
        features = user.split("FEATURES: ", 1)[1].split("\n", 1)[0]
        quotes = {
            line.split("]", 1)[0][1:]: line.split('"', 1)[1][:110]
            for line in user.split("EVIDENCE:\n", 1)[1].split("\n")
            if line.startswith("[")
        }
        label = row["label"]
        print(f"## {row['id']}\nIDEA {idea}\nSTUDENT {student}\nFEATURES {features}")
        print(f"LABEL score={label['score']} conf={label['confidence']} abstain={label['abstain']}")
        print(f"REASON {label['reason']}")
        for cid in label["evidence_ids"]:
            print(f"  cites {cid}: {quotes.get(cid, '?')}")
        print()


def target_split(row: dict[str, Any], reviewed: bool, val_ideas: set[str]) -> str | None:
    """train, val or test; None for a test row nobody reviewed (the test set is checked only)."""
    if row["split"] == "test":
        return "test" if reviewed else None
    return "val" if row["idea_card"] in val_ideas else "train"


def export() -> int:
    rows, decided = load(), reviews()
    train_ideas = sorted({r["idea_card"] for r in rows if r["split"] == "train"})
    random.Random(SEED).shuffle(train_ideas)
    val_ideas = set(train_ideas[: max(1, round(len(train_ideas) * VAL_SHARE))])
    files: dict[str, list[str]] = {"train": [], "val": [], "test": []}
    unreviewed = dropped = 0
    for row in rows:
        review = decided.get(row["id"])
        label = final_label(row, review)
        if label is None:
            dropped += 1
            continue
        split = target_split(row, review is not None, val_ideas)
        if split is None:
            unreviewed += 1
            continue
        messages = row["messages"] + [{"role": "assistant", "content": answer_text(label)}]
        meta = {"id": row["id"], "dimension": row["dimension"], "reviewed": review is not None}
        if review is not None:
            meta["reviewed_by"] = review.get("by", "")
        files[split].append(json.dumps({"messages": messages, "meta": meta}, ensure_ascii=False))
    for split, lines in files.items():
        text = "\n".join(lines) + "\n"
        (DATA / f"{split}.jsonl").write_text(text, encoding="utf-8", newline="\n")
    counts = {k: len(v) for k, v in files.items()}
    print(f"wrote {counts}; dropped {dropped}; unreviewed test rows left out {unreviewed}")
    if counts["test"] < 60:
        print("the guide asks for at least 60 checked test examples", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["show", "export"])
    parser.add_argument("--split", default="test")
    args = parser.parse_args()
    if args.command == "show":
        show(args.split)
        return 0
    return export()


if __name__ == "__main__":
    sys.exit(main())
