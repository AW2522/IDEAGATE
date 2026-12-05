"""Every outgoing request of IdeaGate goes through Fetcher.get (M5).

Order of checks for one URL:
  1. https only, host on the allow-list (config/tools.yaml)
  2. answered from the Redis cache if a fresh copy exists
  3. robots.txt of the host allows our User-Agent (a missing robots.txt allows all)
  4. a slot in the per-host rate limit (Redis, shared by all replicas)
  5. the request itself: redirects followed by hand so every hop is re-checked,
     the body is read up to the host's size limit, and 429/5xx/network errors are
     retried with exponential back-off (honouring Retry-After)
  6. the run budget: a caller that names its run (X-Run-Id, kept in `current_run`) may
     make at most `run_budget.max_requests` network requests and read `max_bytes` bytes
     per run; cache answers are free. Without a run id only the per-host limits apply
     (the scheduled scouts, which have their own item limits).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import urllib.robotparser
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

import httpx
from prometheus_client import Counter
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import HostRules, ToolsConfig

log = logging.getLogger(__name__)

FETCHES = Counter(
    "ideagate_tool_fetches_total", "Outgoing requests by host and outcome", ["host", "outcome"]
)

BUDGET_STOPS = Counter("ideagate_tool_budget_stops_total", "Requests refused by a run budget")

MAX_REDIRECTS = 3
ROBOTS_TTL_SECONDS = 86400
MAX_RETRY_AFTER_SECONDS = 30.0

Sleep = Callable[[float], Awaitable[None]]

# The run the current request belongs to (set by the HTTP layer from X-Run-Id).
current_run: ContextVar[str | None] = ContextVar("current_run", default=None)


class FetchError(Exception):
    """A request that M5 refuses or cannot complete. `status` is the HTTP answer of M5."""

    status = 502

    def __init__(self, detail: str, retry_after: int | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.retry_after = retry_after


class NotAllowed(FetchError):
    status = 403


class RobotsDisallowed(FetchError):
    status = 403


class RateLimited(FetchError):
    status = 429


class BudgetExceeded(FetchError):
    """The run used its M5 budget. Retry-After is the budget's lifetime, so callers
    that retry only after short waits (the scouts) give up at once."""

    status = 429


class TooLarge(FetchError):
    status = 502


class UpstreamFailed(FetchError):
    status = 502


class Unavailable(FetchError):
    """Redis (rate limits, cache) is down: M5 refuses to fetch rather than overload a host."""

    status = 503


@dataclass(frozen=True)
class FetchResult:
    url: str
    final_url: str
    status_code: int
    content_type: str
    body: bytes
    fetched_at: datetime
    cached: bool = False
    retry_after: str | None = None  # the server's Retry-After header, if any


class Fetcher:
    def __init__(
        self,
        config: ToolsConfig,
        redis: Redis,
        client: httpx.AsyncClient,
        user_agent: str,
        *,
        max_wait_seconds: float = 10.0,
        sleep: Sleep = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self.redis = redis
        self.client = client
        self.user_agent = user_agent
        self.max_wait_seconds = max_wait_seconds
        self._sleep = sleep
        self._clock = clock

    # ---------------------------------------------------------------- public

    async def get(
        self, url: str, *, headers: dict[str, str] | None = None, use_cache: bool = True
    ) -> FetchResult:
        try:
            return await self._get(url, headers or {}, use_cache)
        except RedisError as exc:
            raise Unavailable("rate limiter unavailable; not fetching") from exc

    async def _get(self, url: str, headers: dict[str, str], use_cache: bool) -> FetchResult:
        host, rules = self._allowed(url)
        key = "m5:cache:" + hashlib.sha256(url.encode()).hexdigest()
        if use_cache and rules.cache_ttl_seconds:
            cached = await self._cache_get(key, url)
            if cached:
                FETCHES.labels(host, "cache_hit").inc()
                return cached
        if not await self._robots_allow(host, rules, url):
            FETCHES.labels(host, "robots_disallowed").inc()
            raise RobotsDisallowed(f"robots.txt of {host} does not allow {urlsplit(url).path}")

        result = await self._request(url, host, rules, headers)
        if result.status_code == 200 and rules.cache_ttl_seconds:
            await self._cache_put(key, result, rules.cache_ttl_seconds)
        FETCHES.labels(host, str(result.status_code)).inc()
        return result

    # ------------------------------------------------------------ allow-list

    def _allowed(self, url: str) -> tuple[str, HostRules]:
        parts = urlsplit(url)
        if parts.scheme != "https":
            raise NotAllowed("only https URLs may be fetched")
        if parts.username or parts.password:
            raise NotAllowed("URLs with credentials are not allowed")
        if parts.port not in (None, 443):
            raise NotAllowed("only the default https port is allowed")
        host = (parts.hostname or "").lower()
        rules = self.config.rules_for(host)
        if rules is None:
            raise NotAllowed(f"host {host or '?'} is not on the allow-list")
        return host, rules

    # --------------------------------------------------------------- caching

    async def _cache_get(self, key: str, url: str) -> FetchResult | None:
        meta_raw, body = await self.redis.mget([key + ":meta", key + ":body"])
        if not meta_raw or body is None:
            return None
        meta = json.loads(meta_raw)
        return FetchResult(
            url=url,
            final_url=meta["final_url"],
            status_code=meta["status_code"],
            content_type=meta["content_type"],
            body=body,
            fetched_at=datetime.fromisoformat(meta["fetched_at"]),
            cached=True,
        )

    async def _cache_put(self, key: str, result: FetchResult, ttl: int) -> None:
        meta = {
            "final_url": result.final_url,
            "status_code": result.status_code,
            "content_type": result.content_type,
            "fetched_at": result.fetched_at.isoformat(),
        }
        pipe = self.redis.pipeline()
        pipe.setex(key + ":meta", ttl, json.dumps(meta))
        pipe.setex(key + ":body", ttl, result.body)
        await pipe.execute()

    # ---------------------------------------------------------------- robots

    async def _robots_allow(self, host: str, rules: HostRules, url: str) -> bool:
        key = f"m5:robots:{host}"
        text = await self.redis.get(key)
        if text is None:
            text = (await self._fetch_robots(host, rules)).encode()
            await self.redis.setex(key, ROBOTS_TTL_SECONDS, text)
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(text.decode("utf-8", "replace").splitlines())
        return parser.can_fetch(self.user_agent, url)

    async def _fetch_robots(self, host: str, rules: HostRules) -> str:
        """robots.txt text. Missing (4xx) means everything is allowed; a server error or
        no answer means nothing is allowed for now (RFC 9309, section 2.3.1)."""
        try:
            result = await self._request(f"https://{host}/robots.txt", host, rules, {})
        except FetchError:
            return "User-agent: *\nDisallow: /\n"
        if 400 <= result.status_code < 500:
            return ""
        if result.status_code >= 500:
            return "User-agent: *\nDisallow: /\n"
        return result.body.decode("utf-8", "replace")

    # ------------------------------------------------------------ rate limit

    async def _take_slot(self, host: str, per_minute: int) -> None:
        """Fixed one-minute window per host. Waits for the next window if that is soon
        enough, otherwise refuses with 429 so the caller can come back later."""
        while True:
            now = self._clock()
            window = int(now // 60)
            key = f"m5:rate:{host}:{window}"
            count = await self.redis.incr(key)
            if count == 1:
                await self.redis.expire(key, 120)
            if count <= per_minute:
                return
            wait = (window + 1) * 60 - now + 0.05
            if wait > self.max_wait_seconds:
                raise RateLimited(f"rate limit for {host} reached", retry_after=int(wait) + 1)
            await self._sleep(wait)

    # ------------------------------------------------------------ run budget

    def _budget_key(self, run: str, what: str) -> str:
        return f"m5:budget:{run}:{what}"

    async def usage(self, run: str) -> dict[str, int]:
        requests, size = await self.redis.mget(
            self._budget_key(run, "requests"), self._budget_key(run, "bytes")
        )
        budget = self.config.run_budget
        return {
            "requests": int(requests or 0),
            "bytes": int(size or 0),
            "max_requests": budget.max_requests,
            "max_bytes": budget.max_bytes,
        }

    async def _charge_request(self) -> None:
        run = current_run.get()
        if run is None:
            return
        budget = self.config.run_budget
        used_bytes = int(await self.redis.get(self._budget_key(run, "bytes")) or 0)
        key = self._budget_key(run, "requests")
        count = await self.redis.incr(key)
        if count == 1:
            await self.redis.expire(key, budget.ttl_seconds)
        if count > budget.max_requests or used_bytes >= budget.max_bytes:
            BUDGET_STOPS.inc()
            raise BudgetExceeded(
                f"run budget used: {count - 1} of {budget.max_requests} requests, "
                f"{used_bytes} of {budget.max_bytes} bytes",
                retry_after=budget.ttl_seconds,
            )

    async def _charge_bytes(self, size: int) -> None:
        run = current_run.get()
        if run is None:
            return
        key = self._budget_key(run, "bytes")
        await self.redis.incrby(key, size)
        await self.redis.expire(key, self.config.run_budget.ttl_seconds)

    # --------------------------------------------------------------- request

    async def _request(
        self, url: str, host: str, rules: HostRules, headers: dict[str, str]
    ) -> FetchResult:
        send = {"User-Agent": self.user_agent, **headers}
        token = rules.token()
        if token:
            send["Authorization"] = f"Bearer {token}"
        last_error = "no attempt made"
        for attempt in range(rules.retries + 1):
            try:
                result = await self._follow(url, host, rules, send)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"{type(exc).__name__}"
                delay = 0.5 * 2**attempt
            else:
                if result.status_code != 429 and result.status_code < 500:
                    return result
                last_error = f"HTTP {result.status_code}"
                delay = _retry_after(result) or 0.5 * 2**attempt
            log.warning("fetch %s failed (%s), attempt %d", url, last_error, attempt + 1)
            if attempt < rules.retries:
                await self._sleep(min(delay, MAX_RETRY_AFTER_SECONDS))
        FETCHES.labels(host, "failed").inc()
        raise UpstreamFailed(f"{host} failed after {rules.retries + 1} attempts: {last_error}")

    async def _follow(
        self, url: str, host: str, rules: HostRules, headers: dict[str, str]
    ) -> FetchResult:
        current, current_host, current_rules = url, host, rules
        for _ in range(MAX_REDIRECTS + 1):
            await self._charge_request()
            await self._take_slot(current_host, current_rules.rate())
            async with self.client.stream(
                "GET",
                current,
                headers=headers,
                timeout=current_rules.timeout_seconds,
                follow_redirects=False,
            ) as resp:
                if resp.is_redirect and "location" in resp.headers:
                    nxt = urljoin(current, resp.headers["location"])
                    current_host, current_rules = self._allowed(nxt)  # every hop re-checked
                    if current_host != host:
                        headers = {k: v for k, v in headers.items() if k != "Authorization"}
                    current = nxt
                    continue
                body = await _read_capped(resp, current_rules.max_bytes)
                await self._charge_bytes(len(body))
                return FetchResult(
                    url=url,
                    final_url=current,
                    status_code=resp.status_code,
                    content_type=resp.headers.get("content-type", ""),
                    body=body,
                    fetched_at=datetime.now(UTC),
                    retry_after=resp.headers.get("retry-after"),
                )
        raise UpstreamFailed(f"more than {MAX_REDIRECTS} redirects")


def _retry_after(result: FetchResult) -> float | None:
    """Seconds from a numeric Retry-After header (the date form is treated as absent)."""
    try:
        return float(result.retry_after) if result.retry_after else None
    except ValueError:
        return None


async def _read_capped(resp: httpx.Response, limit: int) -> bytes:
    declared = resp.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise TooLarge(f"response is {declared} bytes, the limit is {limit}")
    chunks: list[bytes] = []
    size = 0
    async for chunk in resp.aiter_bytes():
        size += len(chunk)
        if size > limit:
            raise TooLarge(f"response is larger than the limit of {limit} bytes")
        chunks.append(chunk)
    return b"".join(chunks)
