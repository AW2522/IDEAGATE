"""Verdict cache in Redis.

The key contains every input that can change a verdict: idea version, profile version,
rubric, weights and engine versions. A rule change therefore never serves an old answer
(Guide Section 12, common mistake 2). Hits and misses are counted for the dashboard.
"""

from __future__ import annotations

from typing import cast

from prometheus_client import Counter
from redis import Redis

from ideagate_common.schemas import Verdict

from .api_models import CacheKeyIn

CACHE_HITS = Counter("ideagate_verdict_cache_hits_total", "Verdict cache hits")
CACHE_MISSES = Counter("ideagate_verdict_cache_misses_total", "Verdict cache misses")


def cache_key(k: CacheKeyIn) -> str:
    return (
        f"verdict:{k.idea_id}:v{k.version}:p{k.profile_version}"
        f":{k.rubrics_version}:{k.weights_version}:{k.engine_version}"
    )


class VerdictCache:
    def __init__(self, redis: Redis, ttl_seconds: int) -> None:
        self.redis = redis
        self.ttl = ttl_seconds

    def get(self, key: CacheKeyIn) -> Verdict | None:
        # The sync client returns bytes or None; redis-py's types also allow async.
        raw = cast(bytes | None, self.redis.get(cache_key(key)))
        if raw is None:
            CACHE_MISSES.inc()
            return None
        CACHE_HITS.inc()
        return Verdict.model_validate_json(raw)

    def put(self, key: CacheKeyIn, verdict: Verdict) -> None:
        self.redis.set(cache_key(key), verdict.model_dump_json(), ex=self.ttl)
