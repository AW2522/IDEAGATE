"""The hosted model (M9 scorers, M12 critic), behind one small interface so tests
can replay recorded answers.

`OpenAICompatClient` talks to any OpenAI-compatible endpoint (Groq now, xAI or the
fine-tuned M10 container later: only LLM_BASE_URL and LLM_MODEL change).
`ReplayClient` returns recorded responses in order: agent logic is tested quickly, for
free and without a model (Project Guide 7, behaviour tests).
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass(frozen=True)
class Completion:
    text: str
    tokens_in: int
    tokens_out: int
    model: str


class LLMError(Exception):
    """The model could not be reached or answered with an error."""


class LLMClient(Protocol):
    model: str

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion: ...


class OpenAICompatClient:
    """Free tiers allow only a few requests at once: at most `max_concurrent` calls run at
    the same time per process, and HTTP 429 waits (Retry-After, capped) and retries."""

    RATE_LIMIT_RETRIES = 5
    MAX_WAIT_S = 30.0  # Groq's free tier resets its tokens-per-minute window within a minute

    def __init__(
        self,
        client: httpx.AsyncClient,
        model: str,
        reasoning_effort: str = "",
        max_concurrent: int = 3,
    ) -> None:
        self.client = client
        self.model = model
        self.reasoning_effort = reasoning_effort
        self._slots = asyncio.Semaphore(max(1, max_concurrent))

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        body: dict[str, object] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        for attempt in range(self.RATE_LIMIT_RETRIES + 1):
            try:
                async with self._slots:
                    response = await self.client.post("/chat/completions", json=body)
            except httpx.HTTPError as exc:
                raise LLMError(f"model unreachable: {type(exc).__name__}") from exc
            if response.status_code != 429 or attempt == self.RATE_LIMIT_RETRIES:
                break
            # Rate limited (free tiers allow few requests per second): wait and retry.
            try:
                wait = float(response.headers.get("retry-after", "1"))
            except ValueError:
                wait = 1.0
            await asyncio.sleep(min(self.MAX_WAIT_S, max(0.5, wait) * (attempt + 1)))
        if response.status_code >= 400:
            # The body may echo the request; keep only the status in logs and traces.
            raise LLMError(f"model returned HTTP {response.status_code}")
        data = response.json()
        usage = data.get("usage") or {}
        return Completion(
            text=data["choices"][0]["message"].get("content") or "",
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
            model=self.model,
        )


class ReplayClient:
    """Plays back recorded completions; raises LLMError when one is an error marker."""

    def __init__(self, responses: list[str | Exception], model: str = "replay@v0") -> None:
        self.responses = list(responses)
        self.model = model
        self.calls: list[tuple[str, str]] = []
        self.last_max_tokens = 0

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        await asyncio.sleep(0)  # behave like a real call: yield to the event loop
        self.calls.append((system, user))
        self.last_max_tokens = max_tokens
        if not self.responses:
            raise LLMError("no recorded response left")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return Completion(item, len(system + user) // 4, len(item) // 4, self.model)


def strip_fence(text: str) -> str:
    """Remove a ```json ... ``` wrapper some models put around JSON (no regex backtracking)."""
    text = text.strip()
    if text.startswith("```"):
        text = text[3:]
        text = text.removeprefix("json")
    return text.removesuffix("```").strip()


class FallbackClient:
    """The fine-tuned model first, the hosted model when it fails (Project Guide 6.2).

    A reply that is not a JSON object counts as a failure: the primary is asked once more,
    then the fallback answers and `fallbacks` grows (exported as a metric by the service).
    The answer's `model` field tells callers which model actually scored.
    """

    def __init__(self, primary: LLMClient, fallback: LLMClient) -> None:
        self.primary = primary
        self.fallback = fallback
        self.model = primary.model
        self.fallbacks = 0

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        for _ in range(2):  # one retry on invalid output
            try:
                done = await self.primary.complete(system, user, max_tokens)
            except LLMError:
                break  # unreachable: no point retrying, go to the fallback
            if _is_json_object(done.text):
                return done
        self.fallbacks += 1
        return await self.fallback.complete(system, user, max_tokens)


def _is_json_object(text: str) -> bool:
    try:
        return isinstance(json.loads(strip_fence(text)), dict)
    except ValueError:
        return False
