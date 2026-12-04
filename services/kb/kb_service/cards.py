"""From a raw item (what a scout found) to an idea card and its chunks (M6i).

Plain rules, no model: the same item always gives the same card, so ingestion can be
re-run safely and the result explained.

- The card id comes from the item's source and source id, so re-ingesting updates it.
- `url_key` and `name_key` are the keys used to spot the same product found twice.
- `niche_tags`: words from a small niche list found in the text, plus the source's own
  topic tags (YC industries, GitHub topics), so the niche filter works for every source.
- Chunks: windows of about 150 words with 30 words of overlap; the first starts with
  the name and summary. Most cards have one or two.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from ideagate_common.schemas import IdeaCard, Source, SourceItem

CARDS_VERSION = "c1"  # bump when these rules change: every card is then rebuilt
CHUNK_WORDS = 150
CHUNK_OVERLAP = 30
MAX_CHUNKS = 8
MAX_TEXT_CHARS = 6000

# A small, fixed niche list. M7 will find niches from the data itself; these keywords
# exist so search can be filtered by niche across all sources from day one.
NICHES: dict[str, tuple[str, ...]] = {
    "education": (
        "education",
        "edtech",
        "student",
        "students",
        "learning",
        "course",
        "courses",
        "tutor",
        "tutoring",
        "school",
        "university",
        "exam",
        "exams",
        "homework",
        "teacher",
        "teachers",
        "flashcard",
        "flashcards",
        "study",
    ),
    "health": (
        "health",
        "healthcare",
        "medical",
        "patient",
        "patients",
        "clinic",
        "clinics",
        "hospital",
        "hospitals",
        "doctor",
        "doctors",
        "mental",
        "therapy",
        "fitness",
        "wellness",
        "nutrition",
    ),
    "fintech": (
        "fintech",
        "finance",
        "financial",
        "payments",
        "payment",
        "banking",
        "bank",
        "invoice",
        "invoices",
        "accounting",
        "lending",
        "insurance",
        "wealth",
        "investing",
        "crypto",
    ),
    "developer-tools": (
        "developer",
        "developers",
        "devtools",
        "api",
        "apis",
        "sdk",
        "cli",
        "debugging",
        "compiler",
        "ide",
        "github",
        "devops",
        "testing",
        "terminal",
        "database",
        "kubernetes",
    ),
    "ai": (
        "ai",
        "llm",
        "llms",
        "gpt",
        "agent",
        "agents",
        "machine-learning",
        "ml",
        "neural",
        "openai",
        "claude",
        "rag",
        "embedding",
        "embeddings",
        "ai-powered",
    ),
    "productivity": (
        "productivity",
        "notes",
        "note",
        "todo",
        "calendar",
        "workflow",
        "workflows",
        "automation",
        "launcher",
        "planner",
        "tasks",
    ),
    "ecommerce": (
        "ecommerce",
        "e-commerce",
        "shop",
        "shopping",
        "retail",
        "marketplace",
        "shopify",
        "checkout",
    ),
    "marketing": (
        "marketing",
        "seo",
        "ads",
        "advertising",
        "growth",
        "social",
        "content",
        "newsletter",
        "influencer",
        "reddit",
    ),
    "security": (
        "security",
        "privacy",
        "encryption",
        "auth",
        "authentication",
        "password",
        "vulnerability",
        "compliance",
        "fraud",
    ),
    "climate": (
        "climate",
        "energy",
        "solar",
        "carbon",
        "battery",
        "batteries",
        "ev",
        "sustainability",
        "emissions",
    ),
    "legal": ("legal", "law", "lawyer", "lawyers", "contract", "contracts", "legaltech"),
    "real-estate": (
        "real",
        "estate",
        "property",
        "rent",
        "rental",
        "housing",
        "mortgage",
        "construction",
    ),
    "gaming": ("game", "games", "gaming", "esports"),
    "hr-recruiting": (
        "hiring",
        "recruiting",
        "recruiter",
        "jobs",
        "job",
        "hr",
        "payroll",
        "talent",
        "interview",
        "interviews",
    ),
    "logistics": (
        "logistics",
        "shipping",
        "supply-chain",
        "warehouse",
        "delivery",
        "freight",
        "fleet",
    ),
    "media": ("video", "audio", "music", "podcast", "podcasts", "photo", "photos", "streaming"),
}
# "real estate" needs both words; one alone ("real", "estate") is too common.
_BOTH_WORDS = {
    "real-estate": (
        {"real", "estate"},
        {"property", "rent", "rental", "housing", "mortgage", "construction"},
    )
}

_YC_BATCH = re.compile(r"^(winter|spring|summer|fall|autumn)\s+\d{4}$|^[wsfx]\d{2}$", re.I)
_LANGUAGES = {
    "python",
    "javascript",
    "typescript",
    "go",
    "rust",
    "java",
    "c++",
    "c",
    "c#",
    "ruby",
    "php",
    "swift",
    "kotlin",
    "shell",
    "html",
    "css",
    "jupyter notebook",
    "dart",
    "scala",
    "lua",
    "r",
    "vue",
    "objective-c",
    "elixir",
    "haskell",
    "zig",
}
_HN_PREFIX = re.compile(r"^(show|launch|ask|tell)\s+hn\s*[:\-–—]\s*", re.I)
# Titles have single spaces (see _product_name), so no repeated \s: linear time.
_PRODUCT_SPLIT = re.compile(r" [–—-] |: | \|| \(|, ")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class CardDraft:
    card: IdeaCard
    external_id: str
    url_key: str
    name_key: str | None
    chunks: list[str] = field(default_factory=list)
    content_hash: str = ""


def card_id(source: str, external_id: str) -> str:
    return "card_" + hashlib.sha256(f"{source}:{external_id}".encode()).hexdigest()[:16]


def url_key(url: str) -> str:
    """The same page written differently gives the same key: no scheme, no `www.`, no
    trailing slash, no query (except the item id of a Hacker News discussion)."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    if host == "news.ycombinator.com":
        item = parse_qs(parts.query).get("id", [""])[0]
        return f"{host}/item?id={item}"
    if host == "github.com":
        path = path.lower()
    return f"{host}{path}"[:300]


def name_key(name: str) -> str | None:
    key = _NON_ALNUM.sub("", name.lower())
    return key[:200] if len(key) >= 4 else None


def _product_name(item: SourceItem) -> tuple[str, str | None]:
    """(display name, product name used for duplicate detection or None)."""
    title = _SPACES.sub(" ", item.title).strip()
    if item.source == Source.GITHUB:
        repo = title.rsplit("/", 1)[-1]
        return title, repo
    if item.source == Source.YC:
        return title, title
    # Hacker News: only launches name a product; an article title is not a product name.
    launch = _HN_PREFIX.match(title)
    name = _HN_PREFIX.sub("", title).strip() or title
    if not launch or not title.lower().startswith(("show", "launch")):
        return name, None
    product = _PRODUCT_SPLIT.split(name, maxsplit=1)[0].strip()
    return name, product if 0 < len(product.split()) <= 4 else None


def niche_tags(item: SourceItem, text: str) -> list[str]:
    found = set(re.findall(r"[a-z0-9+#-]+", text.lower()))
    tags = {
        niche
        for niche, keywords in NICHES.items()
        if niche not in _BOTH_WORDS and found & set(keywords)
    }
    for niche, (together, alone) in _BOTH_WORDS.items():
        if together <= found or found & alone:
            tags.add(niche)
    if item.source in (Source.YC, Source.GITHUB):
        for tag in item.tags:
            clean = tag.strip().lower()
            if clean and not _YC_BATCH.match(clean) and clean not in _LANGUAGES:
                tags.add(_NON_ALNUM.sub("-", clean).strip("-")[:40])
    return sorted(t for t in tags if t)[:16]


def _stage(item: SourceItem) -> str:
    if item.source == Source.YC:
        return "yc-backed" if item.metrics.get("active", 1.0) else "yc-inactive"
    if item.source == Source.GITHUB:
        return "open-source"
    return "launched" if "show_hn" in item.tags else "discussion"


def chunk(text: str) -> list[str]:
    words = text.split()
    if not words:
        return []
    chunks: list[str] = []
    start = 0
    step = CHUNK_WORDS - CHUNK_OVERLAP
    while start < len(words) and len(chunks) < MAX_CHUNKS:
        chunks.append(" ".join(words[start : start + CHUNK_WORDS]))
        if start + CHUNK_WORDS >= len(words):
            break
        start += step
    return chunks


def build(item: SourceItem, *, model: str) -> CardDraft:
    """One raw item to one card. `model` (the embedder's name) is part of the content
    hash: changing the model re-embeds every card."""
    name, product = _product_name(item)
    body = _SPACES.sub(" ", item.summary).strip()
    first_paragraph = item.summary.strip().split("\n\n", 1)[0]
    summary = _SPACES.sub(" ", first_paragraph).strip() or name
    text = f"{name}. {body}" if body else name
    text = text[:MAX_TEXT_CHARS]
    card = IdeaCard(
        id=card_id(item.source.value, item.external_id),
        name=name[:200],
        summary=summary[:500],
        niche_tags=niche_tags(item, text),
        stage=_stage(item),
        source=item.source.value,
        url=item.url,
        published_at=item.published_at.date() if item.published_at else None,
        fetched_at=item.fetched_at.date(),
        text=text,
    )
    chunks = chunk(text)
    fingerprint = json.dumps(
        [CARDS_VERSION, model, card.model_dump(mode="json", exclude={"fetched_at"}), chunks],
        sort_keys=True,
    )
    return CardDraft(
        card=card,
        external_id=item.external_id,
        url_key=url_key(item.url) if item.url else f"{item.source.value}:{item.external_id}",
        name_key=name_key(product) if product else None,
        chunks=chunks,
        content_hash=hashlib.sha256(fingerprint.encode()).hexdigest(),
    )
