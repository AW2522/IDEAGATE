"""Connectors: one per public source. Each builds the source's API URL, fetches it through
the Fetcher (allow-list, robots, rate limit, cache) and returns sanitised SourceItems.

  hn      Hacker News stories via the Algolia search API
  github  repositories via the GitHub search API (GITHUB_TOKEN optional, raises the limit)
  yc      Y Combinator companies via the public yc-oss dataset (one daily-refreshed file)
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from ideagate_common.schemas import Source, SourceItem

from .fetcher import Fetcher, UpstreamFailed
from .sanitiser import clean

HN_API = "https://hn.algolia.com/api/v1"
GITHUB_API = "https://api.github.com/search/repositories"
YC_DATASET = "https://yc-oss.github.io/api/companies/all.json"
GITHUB_PAGE = 100  # the most GitHub returns per page


class _Cleaner:
    """Cleans text fields and counts the instructions removed for one item."""

    def __init__(self) -> None:
        self.removed = 0

    def __call__(self, text: object, limit: int) -> str:
        cleaned, removed = clean(str(text or ""), is_html=True)
        self.removed += removed
        return cleaned[:limit]


async def _json(fetcher: Fetcher, url: str, headers: dict[str, str] | None = None) -> Any:
    result = await fetcher.get(url, headers=headers)
    if result.status_code != 200:
        raise UpstreamFailed(f"{url.split('?')[0]} answered HTTP {result.status_code}")
    try:
        return json.loads(result.body)
    except ValueError as exc:
        raise UpstreamFailed("source did not return valid JSON") from exc


def _since(days: int | None) -> date | None:
    return (datetime.now(UTC) - timedelta(days=days)).date() if days else None


def _timestamp(value: object) -> datetime | None:
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value, UTC)
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return None


# -------------------------------------------------------------------- Hacker News


async def hacker_news(
    fetcher: Fetcher, query: str, limit: int, days: int | None
) -> list[SourceItem]:
    """With a query: matching stories by relevance. Without: the newest Show HN launches."""
    params: dict[str, str | int] = {"hitsPerPage": min(limit, 1000)}
    if query:
        endpoint, params["query"], params["tags"] = "search", query, "story"
    else:
        endpoint, params["tags"] = "search_by_date", "show_hn"
    since = _since(days)
    if since:
        start = datetime(since.year, since.month, since.day, tzinfo=UTC)
        params["numericFilters"] = f"created_at_i>{int(start.timestamp())}"
    data = await _json(fetcher, f"{HN_API}/{endpoint}?{urlencode(params)}")
    fetched = datetime.now(UTC)
    items = []
    for hit in data.get("hits", [])[:limit]:
        tidy = _Cleaner()
        item_id = str(hit["objectID"])
        items.append(
            SourceItem(
                source=Source.HN,
                external_id=item_id,
                title=tidy(hit.get("title"), 500),
                summary=tidy(hit.get("story_text"), 5000),
                url=hit.get("url") or f"https://news.ycombinator.com/item?id={item_id}",
                published_at=_timestamp(hit.get("created_at")),
                tags=[t for t in hit.get("_tags", []) if t in ("show_hn", "ask_hn", "story")],
                metrics={
                    "points": float(hit.get("points") or 0),
                    "comments": float(hit.get("num_comments") or 0),
                },
                fetched_at=fetched,
                injections_removed=tidy.removed,
            )
        )
    return items


# ------------------------------------------------------------------------ GitHub


async def github(fetcher: Fetcher, query: str, limit: int, days: int | None) -> list[SourceItem]:
    """Repositories matching the query, newest first by stars, created in the last `days`."""
    terms = [query.strip() or "stars:>20"]
    since = _since(days)
    if since:
        terms.append(f"created:>{since.isoformat()}")
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    fetched = datetime.now(UTC)
    items: list[SourceItem] = []
    page = 1
    per_page = min(GITHUB_PAGE, limit)
    while len(items) < limit:
        params = {
            "q": " ".join(terms),
            "sort": "stars",
            "order": "desc",
            "per_page": per_page,
            "page": page,
        }
        data = await _json(fetcher, f"{GITHUB_API}?{urlencode(params)}", headers)
        repos = data.get("items", [])
        for repo in repos:
            tidy = _Cleaner()
            tags = [*repo.get("topics", []), *([repo["language"]] if repo.get("language") else [])]
            items.append(
                SourceItem(
                    source=Source.GITHUB,
                    external_id=str(repo["id"]),
                    title=tidy(repo.get("full_name"), 500),
                    summary=tidy(repo.get("description"), 5000),
                    url=repo["html_url"],
                    published_at=_timestamp(repo.get("created_at")),
                    tags=[tidy(t, 100) for t in tags],
                    metrics={
                        "stars": float(repo.get("stargazers_count") or 0),
                        "forks": float(repo.get("forks_count") or 0),
                    },
                    fetched_at=fetched,
                    injections_removed=tidy.removed,
                )
            )
        # GitHub search returns at most 1,000 results; stop at the last page.
        if len(repos) < per_page or page * GITHUB_PAGE >= 1000:
            break
        page += 1
    return items[:limit]


# ---------------------------------------------------------------------------- YC


async def y_combinator(
    fetcher: Fetcher, query: str, limit: int, days: int | None
) -> list[SourceItem]:
    """Companies from the YC directory dataset, newest launches first. A query keeps only
    companies whose name, one-liner, industry or tags contain every word of it."""
    data = await _json(fetcher, YC_DATASET)
    words = query.lower().split()
    since = _since(days)
    fetched = datetime.now(UTC)
    chosen = []
    for company in sorted(data, key=lambda c: c.get("launched_at") or 0, reverse=True):
        launched = _timestamp(company.get("launched_at"))
        if since and launched and launched.date() < since:
            continue
        haystack = (
            " ".join(
                str(company.get(k) or "") for k in ("name", "one_liner", "industry", "subindustry")
            ).lower()
            + " "
            + " ".join(company.get("tags") or []).lower()
        )
        if words and not all(w in haystack for w in words):
            continue
        chosen.append((company, launched))
        if len(chosen) >= limit:
            break
    items = []
    for company, launched in chosen:
        tidy = _Cleaner()
        one_liner = tidy(company.get("one_liner"), 500)
        description = tidy(company.get("long_description"), 4000)
        tags = [*(company.get("tags") or []), company.get("industry"), company.get("batch")]
        items.append(
            SourceItem(
                source=Source.YC,
                external_id=str(company.get("slug") or company["id"]),
                title=tidy(company.get("name"), 500),
                summary=f"{one_liner}\n\n{description}".strip()[:5000],
                url=company.get("url") or company.get("website") or "",
                published_at=launched,
                tags=[tidy(t, 100) for t in tags if t],
                metrics={
                    "team_size": float(company.get("team_size") or 0),
                    "active": 1.0 if company.get("status") == "Active" else 0.0,
                },
                fetched_at=fetched,
                injections_removed=tidy.removed,
            )
        )
    return items


Connector = Callable[[Fetcher, str, int, int | None], Awaitable[list[SourceItem]]]

CONNECTORS: dict[Source, Connector] = {
    Source.HN: hacker_news,
    Source.GITHUB: github,
    Source.YC: y_combinator,
}
