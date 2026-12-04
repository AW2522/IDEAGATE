"""Hybrid search (M6): meaning + keywords, fused, then re-ordered by a reranker.

1. Vector search: the query's embedding against every chunk's (pgvector, HNSW index).
   Finds chunks that *mean* the same thing in other words.
2. Full-text search: Postgres `tsvector` on the same chunks. Finds exact words such as
   product names, acronyms and rare terms, where embeddings are weak.
3. Reciprocal Rank Fusion (RRF): a chunk's score is sum(1 / (60 + rank)) over the two
   lists. It needs no score calibration between the two searches, only ranks.
4. Best chunk per card, so one long card cannot fill the results.
5. Rerank: the cross-encoder reads (query, chunk) pairs of the top 30 and re-orders them.

Every hit is an EvidenceItem with id `card_x#cN`, which agents must cite (M9, M12).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from ideagate_common.schemas import EvidenceItem

from .inference import Embedder, Reranker
from .store import Candidate, ChunkHit, Filters, KbStore

RRF_K = 60
CANDIDATES = 50  # per search
RERANK_TOP = 30
QUOTE_CHARS = 600


@dataclass(frozen=True)
class Hit:
    evidence: EvidenceItem
    name: str
    score: float
    fused: float
    niche_tags: list[str]


def fuse(*lists: Sequence[Candidate], k: int = RRF_K) -> list[tuple[tuple[str, int], float]]:
    """RRF over chunk lists, then keep only the best chunk of each card."""
    scores: dict[tuple[str, int], float] = {}
    for candidates in lists:
        for c in candidates:
            key = (c.card_id, c.chunk_no)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + c.rank)
    best: dict[str, tuple[tuple[str, int], float]] = {}
    for key, score in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])):
        best.setdefault(key[0], (key, score))
    return sorted(best.values(), key=lambda kv: (-kv[1], kv[0]))


def quote(text: str, limit: int = QUOTE_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + " …"


class Searcher:
    def __init__(self, store: KbStore, embedder: Embedder, reranker: Reranker | None) -> None:
        self.store = store
        self.embedder = embedder
        self.reranker = reranker

    def search(
        self, query: str, *, limit: int = 10, filters: Filters | None = None, rerank: bool = True
    ) -> list[Hit]:
        filters = filters or Filters()
        vector = self.store.vector_candidates(self.embedder.embed_query(query), filters, CANDIDATES)
        keyword = self.store.text_candidates(query, filters, CANDIDATES)
        fused = fuse(vector, keyword)
        top = fused[: max(limit, RERANK_TOP) if rerank and self.reranker else limit]
        chunks = self.store.chunks([key for key, _ in top])
        found = [(chunks[key], score) for key, score in top if key in chunks]
        if rerank and self.reranker and found:
            scores = self.reranker.score(query, [hit.text for hit, _ in found])
            ranked = sorted(
                zip(found, scores, strict=True), key=lambda x: (-x[1], -x[0][1], x[0][0].card_id)
            )
            results = [(hit, fused_score, score) for (hit, fused_score), score in ranked]
        else:
            results = [(hit, s, s) for hit, s in found]
        now = datetime.now(UTC)
        return [_hit(c, score, fused_score, now) for c, fused_score, score in results[:limit]]


def _hit(chunk: ChunkHit, score: float, fused: float, now: datetime) -> Hit:
    return Hit(
        evidence=EvidenceItem(
            evidence_id=f"{chunk.card_id}#c{chunk.chunk_no}",
            card_id=chunk.card_id,
            quote=quote(chunk.text),
            source=chunk.source,
            url=chunk.url,
            retrieved_at=now,
        ),
        name=chunk.name,
        score=round(score, 6),
        fused=round(fused, 6),
        niche_tags=chunk.niche_tags,
    )
