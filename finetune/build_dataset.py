"""M10t step 1: build the fine-tuning dataset (Project Guide 6.1).

What it does, and why:
1. Picks IDEAS from the knowledge base (real products from YC, HN and GitHub), 20 per source,
   so the model sees varied domains. Ideas used as answers in the retrieval test set are
   skipped: the guide forbids training on labelled evaluation ideas.
2. Retrieves EVIDENCE for each idea from M6 (the same search M3 uses), leaving out the idea's
   own card, so the examples look exactly like real scoring calls.
3. Gives each idea a STUDENT PROFILE from a small fixed set, so feasibility and learning
   scores vary with the student, as they do in the product.
4. Builds the PROMPT with M9's own `build_prompt`, for all six dimensions. The fine-tuned
   model must see the same format that M9 sends, or it would be trained for a different task.
5. Asks the hosted model (the "teacher") for a draft LABEL: score, confidence, cited ids,
   reason. The labels are then checked (step 2, `review.py`) before evaluation uses them.
6. SPLITS BY IDEA (80/20): all six rows of an idea go to the same side, so the test set
   never contains an idea the model was trained on (no leakage).

Output: finetune/data/examples.jsonl, one example per line (resumable: done rows are kept).

Run (compose up, kb ready):
    python finetune/build_dataset.py --ideas 60
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[1]
for extra in ("libs/common", "services/scorers"):
    sys.path.insert(0, str(ROOT / extra))

from ideagate_common.llm import LLMError, strip_fence  # noqa: E402
from ideagate_common.schemas import (  # noqa: E402
    Dimension,
    EvidenceItem,
    ScoreRequest,
    StudentProfile,
)
from scorer_service.features import NicheSignal, compute  # noqa: E402
from scorer_service.rubrics import load_rubrics  # noqa: E402
from scorer_service.scoring import MAX_EVIDENCE, MAX_TOKENS, ModelScore, build_prompt  # noqa: E402

OUT = ROOT / "finetune" / "data" / "examples.jsonl"
SEED = 13
TEST_SHARE = 0.2
KB_URL = "http://localhost:8006"  # M6 from docker compose (fixed: never taken from input)

# Four typical students: the same idea should score differently for each of them.
PROFILES = [
    {"skills": ["python", "react", "sql"], "hours_per_week": 10, "weeks_available": 12,
     "team_size": 2, "compute": "laptop", "goal": "course_project", "interests": []},
    {"skills": ["javascript", "react", "node"], "hours_per_week": 6, "weeks_available": 8,
     "team_size": 1, "compute": "laptop", "goal": "portfolio", "interests": []},
    {"skills": ["python", "pytorch", "docker", "fastapi"], "hours_per_week": 15,
     "weeks_available": 16, "team_size": 3, "compute": "free_gpu", "goal": "startup",
     "interests": []},
    {"skills": ["java", "android", "firebase"], "hours_per_week": 8, "weeks_available": 14,
     "team_size": 2, "compute": "laptop", "goal": "portfolio", "interests": []},
]  # fmt: skip


def read_env(path: Path) -> dict[str, str]:
    """KEY=value lines of .env (values are never printed)."""
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def host_database_url(env: dict[str, str]) -> str:
    """.env points at the compose host name `postgres`; from the laptop it is localhost."""
    url = os.environ.get("DATABASE_URL") or env["DATABASE_URL"]
    url = url.replace("postgresql+psycopg://", "postgresql://")
    return url.replace("@postgres:", "@localhost:")


def labelled_ids() -> set[str]:
    """source:external_id of every card that is an answer in the retrieval test set."""
    data = json.loads((ROOT / "eval/retrieval/queries.json").read_text(encoding="utf-8"))
    return {item for q in data["queries"] for item in q["relevant"]}


def pick_ideas(
    db_url: str, per_source: int, extra: int = 0, extra_split: str = "test"
) -> list[dict[str, Any]]:
    skip = labelled_ids()
    rng = random.Random(SEED)
    ideas: list[dict[str, Any]] = []
    products: list[Any] = []
    with psycopg.connect(db_url) as conn:
        for source in ("yc", "hn", "github"):
            rows = conn.execute(
                "SELECT id, source, external_id, name, summary FROM idea_cards "
                "WHERE source = %s AND duplicate_of IS NULL AND length(summary) >= 60 "
                "ORDER BY id",
                (source,),
            ).fetchall()
            rows = [r for r in rows if f"{r[1]}:{r[2]}" not in skip]
            chosen = rng.sample(rows, per_source)
            for card_id, src, _ext, name, summary in chosen:
                text = f"{name}: {' '.join(summary.split())}"
                ideas.append({"card_id": card_id, "source": src, "text": text[:600]})
            if source != "hn":  # YC and GitHub cards are always products
                taken = {r[0] for r in chosen}
                products.extend(r for r in rows if r[0] not in taken)
    # Top-up (after review dropped non-ideas): more product ideas, never one used above,
    # drawn with their own seed so the first sample stays exactly the same.
    for card_id, src, _ext, name, summary in random.Random(SEED + 1).sample(products, extra):
        text = f"{name}: {' '.join(summary.split())}"
        ideas.append({"card_id": card_id, "source": src, "text": text[:600], "split": extra_split})
    return ideas


async def evidence_for(kb: httpx.AsyncClient, idea: dict[str, Any]) -> list[EvidenceItem]:
    resp = await kb.post("/search", json={"query": idea["text"][:500], "limit": 12})
    resp.raise_for_status()
    hits = [h["evidence"] for h in resp.json()["hits"]]
    items = [EvidenceItem.model_validate(e) for e in hits if e["card_id"] != idea["card_id"]]
    return items[:MAX_EVIDENCE]


class Teachers:
    """Hosted models that draft labels, in order of preference.

    Groq's free tier limits each model per minute (wait and retry) and per day (that model is
    done for today: the next one takes over). Each row records which teacher labelled it.
    """

    def __init__(self, http: httpx.AsyncClient, models: list[str]) -> None:
        self.http = http
        self.models = [m.strip() for m in models if m.strip()]

    async def ask(self, system: str, user: str) -> tuple[str, str]:
        while self.models:
            model = self.models[0]
            body: dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0,
                "max_tokens": MAX_TOKENS,
                "response_format": {"type": "json_object"},
            }
            if model.startswith("openai/gpt-oss"):
                body["reasoning_effort"] = "low"
            try:
                resp = await self.http.post("/chat/completions", json=body)
            except httpx.HTTPError as exc:
                raise LLMError(f"unreachable: {type(exc).__name__}") from exc
            if resp.status_code == 429:
                if "per day" in resp.text:
                    print(f"{model}: daily quota used up, next teacher", flush=True)
                    self.models.pop(0)
                    continue
                await asyncio.sleep(min(60.0, float(resp.headers.get("retry-after", "5"))))
                continue
            if resp.status_code != 200:
                raise LLMError(f"{model} HTTP {resp.status_code}")
            return resp.json()["choices"][0]["message"]["content"], model
        raise LLMError("no teacher left")


EVIDENCE_RULE = (
    "\n\nYour previous reply cited no id from EVIDENCE. Every score must cite at least one "
    "evidence id that appears above (or set abstain to true). Reply with the JSON object only."
)


async def draft_label(
    teachers: Teachers, system: str, user: str, known: set[str]
) -> tuple[dict[str, Any], str]:
    """The teacher's label, held to M9's evidence rule.

    M9 rejects a score that cites no retrieved id, so such a label would teach the student
    model to break the rule. The teacher gets one correction; a second miss drops the row.
    """
    for prompt in (user, user + EVIDENCE_RULE):
        text, model = await teachers.ask(system, prompt)
        try:
            answer = ModelScore.model_validate(json.loads(strip_fence(text)))
        except ValueError:
            continue  # invalid JSON: the second round asks again
        cited = sorted({i for i in answer.evidence_ids if i in known})
        if answer.abstain or cited:
            label = {
                "score": round(answer.score, 1),
                "confidence": round(answer.confidence, 2),
                "evidence_ids": cited,
                "reason": " ".join(answer.reason.split())[:1000],  # trimmed by splits.py
                "abstain": answer.abstain,
            }
            return label, model
    raise LLMError("no valid label after one correction (evidence rule)")


def split_of(card_id: str, test_ids: set[str]) -> str:
    return "test" if card_id in test_ids else "train"


@dataclass
class Run:
    """What one build run shares across ideas: clients, rubrics, rows already written."""

    teachers: Teachers
    kb: httpx.AsyncClient
    rubrics: Any
    done: set[str]
    test_ids: set[str]
    written: int = 0
    failed: int = 0


async def label_idea(run: Run, idea: dict[str, Any], profile: StudentProfile, out: Any) -> None:
    """Six rows for one idea (one per dimension), skipping rows written by an earlier run."""
    evidence = await evidence_for(run.kb, idea)
    known = {e.evidence_id for e in evidence}
    for dim in Dimension:
        row_id = f"{idea['card_id']}:{dim.value}"
        if row_id in run.done:
            continue
        req = ScoreRequest(
            dimension=dim, idea_text=idea["text"], profile=profile, evidence=evidence
        )
        features = compute(dim, req.idea_text, profile, evidence, NicheSignal())
        rubric = run.rubrics.rubrics[dim]
        system, user = build_prompt(rubric.prompt_text(), req, features)
        try:
            label, teacher = await draft_label(run.teachers, system, user, known)
        except LLMError as exc:
            run.failed += 1
            print(f"skip {row_id}: {exc}", flush=True)
            if not run.teachers.models:
                return
            continue
        row = {
            "id": row_id,
            "idea_card": idea["card_id"],
            "source": idea["source"],
            "dimension": dim.value,
            "rubric": rubric.tag,
            "split": idea.get("split") or split_of(idea["card_id"], run.test_ids),
            "teacher": teacher,
            "label": label,
            "review": {"status": "draft"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
        out.flush()
        run.written += 1


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ideas", type=int, default=60, help="total ideas (6 rows each)")
    parser.add_argument("--extra", type=int, default=0, help="extra product ideas (top-up)")
    parser.add_argument("--extra-split", default="test", choices=["train", "test"])
    parser.add_argument(
        "--teachers",
        default="openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b",
        help="hosted models in order; the next takes over when a daily quota ends",
    )
    args = parser.parse_args()

    env = read_env(ROOT / ".env")
    ideas = pick_ideas(host_database_url(env), args.ideas // 3, args.extra, args.extra_split)
    order = sorted(i["card_id"] for i in ideas if "split" not in i)  # top-ups keep their split
    random.Random(SEED).shuffle(order)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        done = {json.loads(line)["id"] for line in OUT.read_text(encoding="utf-8").splitlines()}

    http = httpx.AsyncClient(
        base_url=env["LLM_BASE_URL"].rstrip("/"),
        headers={"Authorization": f"Bearer {env['LLM_API_KEY']}"},
        timeout=90,
    )
    run = Run(
        teachers=Teachers(http, args.teachers.split(",")),
        kb=httpx.AsyncClient(base_url=KB_URL, timeout=60),
        rubrics=load_rubrics(ROOT / "rubrics"),
        done=done,
        test_ids=set(order[: round(len(order) * TEST_SHARE)]),
    )
    with OUT.open("a", encoding="utf-8", newline="\n") as out:
        for n, idea in enumerate(ideas):
            if not run.teachers.models:
                print("every teacher's daily quota is used up: run again later to resume")
                break
            profile = StudentProfile.model_validate(
                {**PROFILES[n % len(PROFILES)], "user_id": "dataset"}
            )
            await label_idea(run, idea, profile, out)
            print(
                f"idea {n + 1}/{len(ideas)} done ({run.written} rows, {run.failed} skipped)",
                flush=True,
            )
    await http.aclose()
    await run.kb.aclose()
    print(f"wrote {run.written} rows to {OUT.relative_to(ROOT)}; {run.failed} skipped")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
