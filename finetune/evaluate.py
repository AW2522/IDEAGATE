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

    python finetune/evaluate.py --model base=8091 --model finetuned=8092 --model hosted
    python finetune/evaluate.py --model openrouter:openai/gpt-oss-20b:free=0.075,0.30
    python finetune/evaluate.py          # rebuild the tables from the saved rows only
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
PROVIDERS = {  # name: (OpenAI-compatible base URL, key variable in .env)
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}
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
        if self.model.startswith(("openai/gpt-oss", "gemini-")):
            # Thinking tokens count against max_tokens: keep them few so the JSON fits.
            body["reasoning_effort"] = "low"
        if "openrouter.ai" in str(self.http.base_url):
            # Reasoning models there spend the whole token budget thinking and return an
            # empty answer (seen with Nemotron): ask for the answer only.
            body["reasoning"] = {"enabled": False}
        for _ in range(40):
            started = time.perf_counter()
            resp = self.http.post("/chat/completions", json=body)
            took = time.perf_counter() - started
            if resp.status_code == 429:
                # Free tier: the per-minute window, or the rolling daily token limit (Groq
                # says how long until enough tokens free up). Latency is measured per try.
                time.sleep(min(900.0, float(resp.headers.get("retry-after", "5")) + 1))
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


def summarise(name: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    errors = [r["error"] for r in rows if "error" in r]
    agree = sum(1 for r in rows if r["valid"] and r["abstain"] == r["label"]["abstain"])
    scored = [r for r in rows if r["valid"] and not r["abstain"]]
    cost = sum(r.get("cost_usd", 0.0) for r in rows)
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


def endpoint(spec: str, env: dict[str, str]) -> Endpoint:
    if spec == "hosted":
        # Groq list price for the hosted model (k8s/app-config.yaml), US$ per million tokens.
        return Endpoint("hosted", env["LLM_BASE_URL"], env["LLM_MODEL"], env["LLM_API_KEY"],
                        0.075, 0.30)  # fmt: skip
    if spec.startswith("hosted:"):
        # Another Groq model: hosted:<model id>=<US$ in per M>,<US$ out per M>
        model, prices = spec.removeprefix("hosted:").split("=", 1)
        p_in, p_out = (float(p) for p in prices.split(","))
        return Endpoint(f"hosted-{model.split('/')[-1]}", env["LLM_BASE_URL"], model,
                        env["LLM_API_KEY"], p_in, p_out)  # fmt: skip
    provider = spec.split(":", 1)[0]
    if provider in PROVIDERS:
        # Another OpenAI-compatible provider: <provider>:<model id>=<US$ in per M>,<US$ out per M>.
        # The URL is fixed here and the key comes from .env, never from the command line.
        url, key_name = PROVIDERS[provider]
        model, prices = spec.split(":", 1)[1].rsplit("=", 1)
        p_in, p_out = (float(p) for p in prices.split(","))
        name = re.sub(r"[^A-Za-z0-9.-]", "-", f"hosted-{provider}-{model.split('/')[-1]}")
        return Endpoint(name, url, model, env[key_name], p_in, p_out)
    # A local llama.cpp server: only its port is taken from the command line, never a URL.
    name, port = spec.split("=", 1)
    return Endpoint(name, f"http://localhost:{int(port)}/v1", name)


def load_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def run(ep: Endpoint, tests: list[dict[str, Any]]) -> None:
    """Answers every test row not answered yet; each row is saved at once, so a run that
    stops (a daily quota, a closed laptop) resumes where it stopped."""
    path = RESULTS / f"{ep.name}.jsonl"
    done = {r["id"] for r in load_rows(path)}
    with path.open("a", encoding="utf-8", newline="\n") as out:
        for test in tests:
            if test["meta"]["id"] in done:
                continue
            messages = test["messages"][:2]
            label = json.loads(test["messages"][2]["content"])
            reply, took, t_in, t_out = ep.ask(messages)
            row = {"id": test["meta"]["id"], "label": label, "reply": reply,
                   "latency_s": round(took, 2), "tokens_in": t_in, "tokens_out": t_out,
                   "cost_usd": (t_in * ep.price_in + t_out * ep.price_out) / 1_000_000,
                   **judge(reply, messages[1]["content"], label)}  # fmt: skip
            row.setdefault("abstain", False)
            row.setdefault("real_ids", False)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            done.add(row["id"])
            print(f"{ep.name}: {len(done)}/{len(tests)}", flush=True)


def markdown(table: list[dict[str, Any]]) -> list[str]:
    columns = ["model", "n", "mae", "within_1", "abstain_agreement", "valid_json",
               "real_evidence", "latency_s", "cost_per_score_usd"]  # fmt: skip
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(str(t[c]) for c in columns) + " |" for t in table]
    return lines


def write_tables() -> None:
    """Two tables from the saved rows: each model on every row it answered, and all models
    on the rows every model answered (the fair comparison while a model is incomplete)."""
    results = {p.stem: load_rows(p) for p in sorted(RESULTS.glob("*.jsonl"))}
    results = {name: rows for name, rows in results.items() if rows}
    every = [summarise(name, rows) for name, rows in results.items()]
    common = set.intersection(*({r["id"] for r in rows} for rows in results.values()))
    same = [
        summarise(name, [r for r in rows if r["id"] in common]) for name, rows in results.items()
    ]
    write = {"encoding": "utf-8", "newline": "\n"}
    (RESULTS / "comparison.json").write_text(
        json.dumps({"all_rows": every, "same_rows": same}, indent=2) + "\n", **write
    )
    text = ["## Each model on every test row it answered", "", *markdown(every), "",
            f"## Same {len(common)} rows for every model", "", *markdown(same)]  # fmt: skip
    (RESULTS / "comparison.md").write_text("\n".join(text) + "\n", **write)
    print("\n".join(text))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model",
        action="append",
        default=[],
        help="name=port (local llama.cpp), `hosted` (.env model), hosted:<id>=<in>,<out> prices "
        "(another Groq model), gemini:<id>=<in>,<out> or openrouter:<id>=<in>,<out>",
    )
    parser.add_argument("--limit", type=int, default=0, help="first N test rows only")
    args = parser.parse_args()

    env = read_env(ROOT / ".env")
    tests = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines()]
    if args.limit:
        tests = tests[: args.limit]
    RESULTS.mkdir(parents=True, exist_ok=True)
    for spec in args.model:
        run(endpoint(spec, env), tests)
    write_tables()
    return 0


if __name__ == "__main__":
    sys.exit(main())
