# Retrieval evaluation set (M6)

Used by `scripts/eval_retrieval.py` and the CI `retrieval` job ([ADR 0008](../../docs/decisions/0008-knowledge-base-ingestion-and-hybrid-search.md)).

| File | Contents |
|---|---|
| `items.jsonl.gz` | 540 real raw items (as saved by the scouts on 2026-12-03): every candidate pooled for the queries, plus 150 random distractors (fixed seed) |
| `queries.json` | 24 queries a student might type, each with the items that answer it (`source:source_id`) |
| `baseline.json` | Scores of hybrid search + rerank on this set; CI fails if a score drops more than `tolerance` below it |

**How the labels were made.** For each query, the candidates were pooled from three
different methods on the full knowledge base (5,525 cards): the top 10 of hybrid search with
rerank, the top 8 of vector search and the top 8 of full-text search. Each pooled card was
judged relevant if it is a product or project that does what the query asks (binary). Two
draft queries were changed: "analytics for Shopify stores" had no relevant card and was
dropped; "marketplace connecting students with tutors" had only AI tutors, so it became "AI
tutor that helps students study".

**Review needed.** The labels were drafted by AI. Please read `queries.json` and fix any
label you disagree with (add or remove ids), then run
`python scripts/eval_retrieval.py --write-baseline` and commit both files. Because the pool
comes partly from the system being measured, the scores are somewhat optimistic.
