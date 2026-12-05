"""Write the human review sheets for the AI-drafted labels (docs/review/).

The brief asks for labels checked by people. The labels were drafted by models and given an
AI second pass; these sheets put each one on a line with what a reviewer needs to judge it,
and a blank column for each member's initials. After both members have checked a sheet, they
record it with `--confirm` (which writes their names into the label files) and commit that.

    python scripts/review_sheets.py                    # (re)write the sheets
    python scripts/review_sheets.py --confirm "Name A" "Name B"   # after the human check
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST = ROOT / "finetune/data/test.jsonl"
REVIEW = ROOT / "finetune/data/review.json"
CASES = ROOT / "eval/verdict/cases.json"
OUT = ROOT / "docs/review"


def cell(text: object, limit: int = 160) -> str:
    s = " ".join(str(text).split()).replace("|", "/")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def finetune_sheet() -> str:
    rows = [json.loads(line) for line in TEST.read_text(encoding="utf-8").splitlines()]
    review = json.loads(REVIEW.read_text(encoding="utf-8"))
    lines = [
        "# Fine-tuning test labels: human check (60 rows)",
        "",
        "Each row is one (idea, dimension) label of `finetune/data/test.jsonl`, drafted by a model",
        "and checked by an AI second pass (`finetune/data/review.json`). Read the idea, the rubric",
        "anchors in `rubrics/`, and the label; write your initials if you agree, or the score you",
        "would give. Change disagreements in `test.jsonl`, then run",
        '`python scripts/review_sheets.py --confirm "<name>" "<name>"`.',
        "",
        "| # | Idea | Dimension | Label | Abstain | Reason given | AI pass | AW | JA |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for n, row in enumerate(rows, 1):
        meta = row["meta"]
        user = row["messages"][1]["content"]
        idea = re.search(r"IDEA: (.*)", user)
        label = json.loads(row["messages"][-1]["content"])
        status = review.get(meta["id"], {}).get("status", "?")
        lines.append(
            f"| {n} | {cell(idea.group(1) if idea else meta['id'], 90)} | {meta['dimension']} "
            f"| {label['score']} | {'yes' if label['abstain'] else 'no'} "
            f"| {cell(label['reason'])} | {status} |  |  |"
        )
    return "\n".join(lines) + "\n"


def verdict_sheet() -> str:
    data = json.loads(CASES.read_text(encoding="utf-8"))
    lines = [
        "# Verdict labelled set: human check (28 cases)",
        "",
        "Each case of `eval/verdict/cases.json` has an expected verdict drafted by AI from its",
        "scores, hours and profile. Write your initials if you agree with the expected verdict,",
        "or the verdict you would expect. Change disagreements in `cases.json`, run",
        "`python eval/verdict/evaluate.py` again, then",
        '`python scripts/review_sheets.py --confirm "<name>" "<name>"`.',
        "",
        "| Case | Category | Idea | Profile | Scores (D/C/Df/F/R/L) | Hours | Expected | Why "
        "| AW | JA |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    order = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]
    for case in data["cases"]:
        scores = "/".join(str(case["scores"].get(d, "abst.")) for d in order)
        lines.append(
            f"| {case['id']} | {case['category']} | {cell(case['idea'], 70)} "
            f"| {case.get('profile', '')} | {scores} | {case.get('estimated_hours', '')} "
            f"| {case['expected']} | {cell(case.get('why', ''), 120)} |  |  |"
        )
    return "\n".join(lines) + "\n"


def confirm(names: list[str]) -> None:
    """Record the human check in the label files (run only after both members checked)."""
    by = " and ".join(names) + " (human check)"
    rows = [json.loads(line) for line in TEST.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        row["meta"]["reviewed_by"] = by
    # newline="\n": the repository uses LF; on Windows write_text would write CRLF.
    TEST.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
        newline="\n",
    )
    review = json.loads(REVIEW.read_text(encoding="utf-8"))
    for entry in review.values():
        entry["by"] = by
    REVIEW.write_text(
        json.dumps(review, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    cases["reviewed_by"] = names
    CASES.write_text(
        json.dumps(cases, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print("recorded:", by)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", nargs="+", metavar="NAME", help="members who checked")
    args = parser.parse_args()
    if args.confirm:
        confirm(args.confirm)
        return
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "finetune-test-labels.md").write_text(finetune_sheet(), encoding="utf-8", newline="\n")
    (OUT / "verdict-cases.md").write_text(verdict_sheet(), encoding="utf-8", newline="\n")
    print("wrote", OUT / "finetune-test-labels.md", "and", OUT / "verdict-cases.md")


if __name__ == "__main__":
    main()
