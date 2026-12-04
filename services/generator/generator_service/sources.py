"""What the debate reads and who checks it: M7 gaps, M6 cards and search, M12 claim check.

`Sources` is a small interface so the debate is tested with in-memory fakes; `HttpSources`
is the real one. Every quote comes from the knowledge base, never from the model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from ideagate_common.schemas import CheckRequest, CheckResponse, Claim, EvidenceItem, NicheGap


@dataclass
class Gap:
    niche_id: str
    niche_name: str
    reason: str
    evidence: list[EvidenceItem] = field(default_factory=list)


class Sources(Protocol):
    async def gaps(self, limit: int) -> list[NicheGap]: ...

    async def interest_niches(self, interests: list[str]) -> dict[str, float]: ...

    async def evidence(self, evidence_ids: list[str]) -> list[EvidenceItem]: ...

    async def similar(self, text: str, limit: int) -> list[EvidenceItem]: ...

    async def check(self, claims: list[Claim], evidence: list[EvidenceItem]) -> CheckResponse: ...


def _quote(card: dict[str, Any]) -> str:
    name = str(card.get("name") or "")
    summary = " ".join(str(card.get("summary") or "").split())
    return f"{name}: {summary}"[:400] if summary else name


class HttpSources:
    def __init__(
        self, analyst: httpx.AsyncClient, kb: httpx.AsyncClient, critic: httpx.AsyncClient
    ) -> None:
        self.analyst, self.kb, self.critic = analyst, kb, critic

    async def gaps(self, limit: int) -> list[NicheGap]:
        response = await self.analyst.get("/gaps", params={"limit": limit})
        response.raise_for_status()
        return [NicheGap.model_validate(g) for g in response.json()]

    async def interest_niches(self, interests: list[str]) -> dict[str, float]:
        """Niche id -> how strongly the student's interests point at it (0-1)."""
        weights: dict[str, float] = {}
        for interest in interests[:3]:
            if len(interest.strip()) < 2:
                continue
            response = await self.analyst.post(
                "/niches/match", json={"text": interest[:500], "limit": 3}
            )
            if response.status_code != 200:
                continue
            for match in response.json():
                niche_id = match["niche"]["id"]
                weights[niche_id] = max(weights.get(niche_id, 0.0), float(match["weight"]))
        return weights

    async def evidence(self, evidence_ids: list[str]) -> list[EvidenceItem]:
        items = []
        for evidence_id in evidence_ids:
            card_id = evidence_id.split("#")[0]
            response = await self.kb.get(f"/cards/{card_id}")
            if response.status_code != 200:
                continue
            card = response.json()
            items.append(
                EvidenceItem(
                    evidence_id=evidence_id,
                    card_id=card_id,
                    quote=_quote(card),
                    source=str(card.get("source", "")),
                    url=str(card.get("url", "")),
                    retrieved_at=datetime.now(UTC),
                )
            )
        return items

    async def similar(self, text: str, limit: int) -> list[EvidenceItem]:
        response = await self.kb.post(
            "/search", json={"query": " ".join(text.split())[:500], "limit": limit}
        )
        response.raise_for_status()
        return [EvidenceItem.model_validate(h["evidence"]) for h in response.json()["hits"]]

    async def check(self, claims: list[Claim], evidence: list[EvidenceItem]) -> CheckResponse:
        body = CheckRequest(claims=claims, evidence=evidence[:50])
        response = await self.critic.post("/check", json=body.model_dump(mode="json"))
        response.raise_for_status()
        return CheckResponse.model_validate(response.json())
