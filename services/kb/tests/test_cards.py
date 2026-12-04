"""Card rules (M6i) and fusion (M6): pure functions, no database."""

from __future__ import annotations

from ideagate_common.schemas import Source
from kb_service import cards
from kb_service.search import fuse, quote
from kb_service.store import Candidate

from .conftest import item


def test_card_id_is_stable_and_differs_per_source() -> None:
    a = cards.build(item(Source.HN, "1", "Show HN: Atlas"), model="m")
    b = cards.build(item(Source.HN, "1", "Show HN: Atlas, renamed"), model="m")
    c = cards.build(item(Source.GITHUB, "1", "x/atlas"), model="m")
    assert a.card.id == b.card.id == cards.card_id("hn", "1")
    assert c.card.id != a.card.id


def test_url_key_ignores_scheme_www_slash_and_query() -> None:
    assert cards.url_key("https://www.Example.com/app/?ref=hn") == "example.com/app"
    assert cards.url_key("http://example.com/app") == "example.com/app"
    assert cards.url_key("https://GitHub.com/Owner/Repo/") == "github.com/owner/repo"
    hn = "https://news.ycombinator.com/item?id=42&utm=x"
    assert cards.url_key(hn) == "news.ycombinator.com/item?id=42"


def test_product_name_only_for_launches_and_repos() -> None:
    show = cards.build(
        item(Source.HN, "1", "Show HN: Study Buddy – flashcards from notes"), model="m"
    )
    article = cards.build(item(Source.HN, "2", "Why students procrastinate"), model="m")
    repo = cards.build(item(Source.GITHUB, "3", "someone/Study-Buddy"), model="m")
    assert show.card.name == "Study Buddy – flashcards from notes"
    assert show.name_key == repo.name_key == "studybuddy"
    assert article.name_key is None
    assert cards.name_key("AI") is None  # too short to identify a product


def test_niche_tags_from_text_and_source_tags_without_noise() -> None:
    yc = item(
        Source.YC,
        "acme",
        "Acme",
        "Payroll for clinics",
        tags=["Summer 2024", "W24", "B2B", "Healthcare"],
    )
    gh = item(Source.GITHUB, "x", "o/x", "A terminal tool", tags=["python", "cli"])
    yc_tags = cards.build(yc, model="m").card.niche_tags
    gh_tags = cards.build(gh, model="m").card.niche_tags
    assert {"health", "hr-recruiting", "b2b", "healthcare"} <= set(yc_tags)
    assert not {"summer-2024", "w24"} & set(yc_tags)
    assert "python" not in gh_tags and {"developer-tools", "cli"} <= set(gh_tags)
    # "real estate" needs both words; "real" alone is not a niche
    assert (
        "real-estate"
        not in cards.build(item(Source.HN, "r", "A real story"), model="m").card.niche_tags
    )
    assert (
        "real-estate"
        in cards.build(item(Source.HN, "s", "Real estate CRM"), model="m").card.niche_tags
    )


def test_chunks_overlap_and_are_capped() -> None:
    text = " ".join(f"w{i}" for i in range(400))
    parts = cards.chunk(text)
    assert [len(p.split()) for p in parts] == [150, 150, 150, 40]
    assert parts[1].split()[0] == "w120"  # 30 words of overlap
    assert len(cards.chunk(" ".join(["w"] * 10_000))) == cards.MAX_CHUNKS
    assert cards.chunk("   ") == []


def test_content_hash_changes_with_content_or_model_not_fetch_date() -> None:
    base = item(Source.HN, "1", "Show HN: Atlas", "maps")
    later = base.model_copy(update={"fetched_at": base.fetched_at.replace(day=4)})
    changed = base.model_copy(update={"summary": "maps for hikers"})
    h = cards.build(base, model="m").content_hash
    assert cards.build(later, model="m").content_hash == h
    assert cards.build(changed, model="m").content_hash != h
    assert cards.build(base, model="other").content_hash != h


def test_fuse_rewards_agreement_and_keeps_best_chunk_per_card() -> None:
    vector = [Candidate("card_a", 1, 1), Candidate("card_b", 1, 2), Candidate("card_a", 2, 3)]
    keyword = [Candidate("card_b", 1, 1), Candidate("card_c", 1, 2)]
    fused = fuse(vector, keyword)
    assert [key for key, _ in fused] == [("card_b", 1), ("card_a", 1), ("card_c", 1)]
    assert fused[0][1] == 1 / 62 + 1 / 61


def test_quote_cuts_on_a_word() -> None:
    assert quote("short") == "short"
    cut = quote("word " * 200, limit=20)
    assert cut.endswith(" …") and len(cut) <= 22 and "wor …" not in cut
