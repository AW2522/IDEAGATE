"""Retrieval quality gate (M6): is search still finding the right cards?

    python scripts/eval_retrieval.py --check            CI: fail if worse than the baseline
    python scripts/eval_retrieval.py --write-baseline   after a deliberate improvement

Needs DATABASE_URL (any database on a Postgres server with pgvector; a throwaway
database is created next to it and dropped afterwards, so real data is never touched)
and MODELS_DIR (scripts/fetch_models.py). Steps:

1. Load the frozen sample eval/retrieval/items.jsonl.gz (540 real raw items: the
   candidates pooled for each query, plus 150 random distractors) into raw_items.
2. Ingest them with the real embedder, exactly as production does (M6i).
3. Run the labelled queries (eval/retrieval/queries.json) through four set-ups: vector
   only, keywords only, hybrid (RRF), hybrid + rerank (what the service uses).
4. Report recall@10, MRR@10 and nDCG@10 per set-up. The gate compares hybrid + rerank
   with eval/retrieval/baseline.json; a drop of more than TOLERANCE fails.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for folder in ("libs/common", "services/profiles", "services/kb"):
    sys.path.insert(0, str(ROOT / folder))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import Engine, create_engine, insert, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from kb_service.cards import card_id  # noqa: E402
from kb_service.inference import OnnxEmbedder, OnnxReranker  # noqa: E402
from kb_service.ingest import Ingester  # noqa: E402
from kb_service.search import Searcher, fuse  # noqa: E402
from kb_service.store import Filters, KbStore, raw_items  # noqa: E402

EVAL_DIR = ROOT / "eval" / "retrieval"
K = 10
TOLERANCE = 0.02
GATED = ("recall_at_10", "mrr_at_10", "ndcg_at_10")


def metrics(ranked: list[str], relevant: set[str]) -> dict[str, float]:
    top = ranked[:K]
    hits = [1.0 if c in relevant else 0.0 for c in top]
    first = next((i for i, h in enumerate(hits, 1) if h), None)
    dcg = sum(h / math.log2(i + 1) for i, h in enumerate(hits, 1))
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(relevant), K) + 1))
    return {
        "recall_at_10": sum(hits) / min(len(relevant), K),
        "mrr_at_10": 1 / first if first else 0.0,
        "ndcg_at_10": dcg / ideal,
    }


def mean(rows: list[dict[str, float]]) -> dict[str, float]:
    return {k: round(sum(r[k] for r in rows) / len(rows), 4) for k in rows[0]}


def load(engine: Engine) -> int:
    now = datetime.now(UTC)
    with gzip.open(EVAL_DIR / "items.jsonl.gz", "rt", encoding="utf-8") as f:
        payloads = [json.loads(line) for line in f]
    with engine.begin() as conn:
        conn.execute(
            insert(raw_items),
            [
                {
                    "source": p["source"],
                    "external_id": p["external_id"],
                    "title": p["title"],
                    "url": p["url"],
                    "payload": p,
                    "first_seen_at": now,
                    "last_seen_at": now,
                    "seen_count": 1,
                }
                for p in payloads
            ],
        )
    return len(payloads)


def evaluate(engine: Engine, models: Path, threads: int) -> dict[str, Any]:
    store = KbStore(engine)
    embedder = OnnxEmbedder(models, threads=threads)
    report = Ingester(store, embedder).run(full=True)
    if not report.ok:
        raise SystemExit(f"ingestion failed: {report.error}")
    searcher = Searcher(store, embedder, OnnxReranker(models, threads=threads))
    queries = json.loads((EVAL_DIR / "queries.json").read_text(encoding="utf-8"))["queries"]
    setups: dict[str, list[dict[str, float]]] = {
        "vector": [],
        "keyword": [],
        "hybrid": [],
        "hybrid_rerank": [],
    }
    per_query = {}
    for q in queries:
        relevant = {card_id(*key.split(":", 1)) for key in q["relevant"]}
        vector = store.vector_candidates(embedder.embed_query(q["query"]), Filters(), 50)
        keyword = store.text_candidates(q["query"], Filters(), 50)
        ranked = {
            "vector": [key[0] for key, _ in fuse(vector)],
            "keyword": [key[0] for key, _ in fuse(keyword)],
            "hybrid": [h.evidence.card_id for h in searcher.search(q["query"], rerank=False)],
            "hybrid_rerank": [h.evidence.card_id for h in searcher.search(q["query"])],
        }
        for name, cards in ranked.items():
            setups[name].append(metrics(cards, relevant))
        per_query[q["id"]] = setups["hybrid_rerank"][-1]["recall_at_10"]
    return {
        "cards": report.counts["cards_new"],
        "duplicates": report.counts["duplicates"],
        "queries": len(queries),
        "setups": {name: mean(rows) for name, rows in setups.items()},
        "recall_per_query": per_query,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write-baseline", action="store_true")
    args = parser.parse_args()

    base = os.environ.get("DATABASE_URL", "")
    if not base:
        raise SystemExit("DATABASE_URL must be set (a Postgres server with pgvector)")
    models = Path(os.environ.get("MODELS_DIR", ROOT / ".models"))
    threads = int(os.environ.get("MODEL_THREADS", "2"))

    name = f"kb_eval_{uuid.uuid4().hex[:10]}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(base).set(database=name).render_as_string(hide_password=False)
    engine = create_engine(url)
    try:
        cfg = Config(str(ROOT / "services" / "profiles" / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.upgrade(cfg, "head")
        print(f"loaded {load(engine)} raw items", flush=True)
        result = evaluate(engine, models, threads)
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()

    print(json.dumps(result, indent=2))
    current = result["setups"]["hybrid_rerank"]
    baseline_file = EVAL_DIR / "baseline.json"
    if args.write_baseline:
        baseline = {"setup": "hybrid_rerank", "tolerance": TOLERANCE, **current}
        baseline_file.write_text(
            json.dumps(baseline, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"baseline written to {baseline_file.relative_to(ROOT)}")
        return 0
    baseline = json.loads(baseline_file.read_text(encoding="utf-8"))
    failed = [
        f"{m}: {current[m]:.4f} < baseline {baseline[m]:.4f} - {baseline['tolerance']}"
        for m in GATED
        if current[m] < baseline[m] - baseline["tolerance"]
    ]
    for line in failed:
        print(f"FAIL {line}")
    if not failed:
        print("retrieval quality gate passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
