"""The fine-tuned model is used first; bad JSON or an outage falls back to the hosted model."""

from __future__ import annotations

import asyncio

from ideagate_common.llm import FallbackClient, LLMError, ReplayClient, strip_fence

GOOD = '{"score": 3, "confidence": 0.7, "evidence_ids": ["card_a#c0"], "reason": "r"}'


def run(client: FallbackClient) -> str:
    return asyncio.run(client.complete("system", "user", 100)).model


def test_valid_primary_answer_is_used() -> None:
    primary = ReplayClient([GOOD], model="scorer-lora@v1")
    hosted = ReplayClient([GOOD], model="hosted")
    client = FallbackClient(primary, hosted)
    assert run(client) == "scorer-lora@v1"
    assert client.fallbacks == 0
    assert hosted.calls == []


def test_invalid_json_is_retried_once_then_falls_back() -> None:
    primary = ReplayClient(["not json", "still not json"], model="scorer-lora@v1")
    hosted = ReplayClient([GOOD], model="hosted")
    client = FallbackClient(primary, hosted)
    assert run(client) == "hosted"
    assert len(primary.calls) == 2
    assert client.fallbacks == 1


def test_retry_that_succeeds_needs_no_fallback() -> None:
    primary = ReplayClient(["oops", "```json\n" + GOOD + "\n```"], model="scorer-lora@v1")
    client = FallbackClient(primary, ReplayClient([], model="hosted"))
    assert run(client) == "scorer-lora@v1"
    assert client.fallbacks == 0


def test_unreachable_primary_falls_back_without_retry() -> None:
    primary = ReplayClient([LLMError("down")], model="scorer-lora@v1")
    client = FallbackClient(primary, ReplayClient([GOOD], model="hosted"))
    assert run(client) == "hosted"
    assert len(primary.calls) == 1


def test_strip_fence_keeps_plain_json() -> None:
    assert strip_fence(GOOD) == GOOD
