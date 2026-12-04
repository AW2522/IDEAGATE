"""M10t step 4: compare the base, fine-tuned and hosted models (Project Guide 6.3).

Every model answers the same checked test prompts (finetune/data/test.jsonl) through an
OpenAI-compatible endpoint: llama.cpp for the two local GGUF models, Groq for the hosted one.
Per model, one row of the comparison table:
  - MAE and share within 1 point of the checked score (rows where both gave a score),
  - abstain agreement (both abstained or both scored),
  - valid-JSON rate (the reply parses into M9's schema),
  - real-evidence rate (every cited id appears in the prompt, and at least one is cited),
  - latency (median seconds) and cost per score.
Per-row answers are kept in finetune/results/<model>.jsonl to find where fine-tuning did not help.

    python finetune/evaluate.py --model base=http://localhost:8091/v1 \\
        --model finetuned=http://localhost:8092/v1 --model hosted
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "libs/common"))
sys.path.insert(0, str(ROOT / "services/scorers"))

from build_dataset import read_env  # noqa: E402

from ideagate_common.llm import strip_fence  # noqa: E402
from scorer_service.scoring import MAX_TOKENS, ModelScore  # noqa: E402

DATA = ROOT / "finetune" / "data" / "test.jsonl"
RESULTS = ROOT / "finetune" / "results"
EVIDENCE_ID = re.compile(r"^\[(card_[0-9a-f]+#c\d+)\]", re.MULTILINE)


class Endpoint:
    def __init__(self, name: str, base_url: str, model: str, key: str = "",
                 price_in: float = 0.0, price_out: float = 0.0) -> None:  # fmt: skip
        self.name, self.model = name, model
        self.price_in, self.price_out = price_in, price_out
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=300)

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, float, int, int]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
            "response_format": {"type": "json_object"},
        }
        if self.model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"
        for _ in range(8):
            started = time.perf_counter()
            resp = self.http.post("/chat/completions", json=body)
            took = time.perf_counter() - started
            if resp.status_code == 429:  # free tier: wait for the minute window
                time.sleep(min(60.0, float(resp.headers.get("retry-after", "5"))))
                continue
            resp.raise_for_status()
            data = resp.json()
            usage = data.get("usage", {})
            text = data["choices"][0]["message"]["content"] or ""
            return text, took, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        raise RuntimeError(f"{self.name}: still rate limited")


def judge(reply: str, prompt: str, label: dict[str, Any]) -> dict[str, Any]:
    known = set(EVIDENCE_ID.findall(prompt))
    try:
        answer = ModelScore.model_validate(json.loads(strip_fence(reply)))
    except ValueError:
        return {"valid": False}
    cited = set(answer.evidence_ids)
    out: dict[str, Any] = {
        "valid": True,
        "score": answer.score,
        "abstain": answer.abstain,
        "real_ids": bool(cited) and cited <= known,
        "invented_ids": sorted(cited - known),
    }
    if not answer.abstain and not label["abstain"]:
        out["error"] = abs(answer.score - label["score"])
    return out


def summarise(name: str, rows: list[dict[str, Any]], cost: float) -> dict[str, Any]:
    n = len(rows)
    errors = [r["error"] for r in rows if "error" in r]
    agree = sum(
        1 for r in rows if r["valid"] and r["abstain"] == r["label"]["abstain"]
    )  # fmt: skip
    scored = [r for r in rows if r["valid"] and not r["abstain"]]
    return {
        "model": name,
        "n": n,
        "mae": round(statistics.mean(errors), 2) if errors else None,
        "within_1": round(sum(e <= 1 for e in errors) / len(errors), 2) if errors else None,
        "abstain_agreement": round(agree / n, 2),
        "valid_json": round(sum(r["valid"] for r in rows) / n, 2),
        "real_evidence": round(sum(r["real_ids"] for r in scored) / len(scored), 2)
        if scored
        else None,
        "latency_s": round(statistics.median(r["latency_s"] for r in rows), 2),
        "cost_per_score_usd": round(cost / n, 6),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model",
        action="append",
        required=True,
        help="name=base_url for a local llama.cpp model, or `hosted` for the .env model",
    )
    parser.add_argument("--limit", type=int, default=0, help="first N test rows only")
    args = parser.parse_args()

    env = read_env(ROOT / ".env")
    tests = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines()]
    if args.limit:
        tests = tests[: args.limit]
    RESULTS.mkdir(parents=True, exist_ok=True)
    table = []
    for spec in args.model:
        if spec == "hosted":
            # Groq list price for the hosted model (k8s/app-config.yaml), US$ per million tokens.
            ep = Endpoint("hosted", env["LLM_BASE_URL"], env["LLM_MODEL"], env["LLM_API_KEY"],
                          0.075, 0.30)  # fmt: skip
        else:
            name, url = spec.split("=", 1)
            ep = Endpoint(name, url, name)
        rows, cost = [], 0.0
        for n, test in enumerate(tests, 1):
            messages = test["messages"][:2]
            label = json.loads(test["messages"][2]["content"])
            reply, took, t_in, t_out = ep.ask(messages)
            cost += (t_in * ep.price_in + t_out * ep.price_out) / 1_000_000
            verdict = judge(reply, messages[1]["content"], label)
            row = {"id": test["meta"]["id"], "label": label, "reply": reply,
                   "latency_s": round(took, 2), **verdict}  # fmt: skip
            row.setdefault("abstain", False)
            row.setdefault("real_ids", False)
            rows.append(row)
            if n % 10 == 0:
                print(f"{ep.name}: {n}/{len(tests)}", flush=True)
        with (RESULTS / f"{ep.name}.jsonl").open("w", encoding="utf-8", newline="\n") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        table.append(summarise(ep.name, rows, cost))
        print(json.dumps(table[-1]), flush=True)

    write = {"encoding": "utf-8", "newline": "\n"}
    (RESULTS / "comparison.json").write_text(json.dumps(table, indent=2) + "\n", **write)
    columns = ["model", "n", "mae", "within_1", "abstain_agreement", "valid_json",
               "real_evidence", "latency_s", "cost_per_score_usd"]  # fmt: skip
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for t in table:
        lines.append("| " + " | ".join(str(t[c]) for c in columns) + " |")
    (RESULTS / "comparison.md").write_text("\n".join(lines) + "\n", **write)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
