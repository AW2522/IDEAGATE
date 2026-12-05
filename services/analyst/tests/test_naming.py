"""Niche names from distinctive words."""

from __future__ import annotations

import pytest

from analyst_service.naming import distinctive_words, niche_names, tokens


def test_tokens_drop_stop_words_and_generic_product_words() -> None:
    words = tokens("Show HN: An open source app to help teams track invoices with Python3")
    assert words == {"track", "invoices", "python3"}


def test_distinctive_words_prefer_words_special_to_a_cluster() -> None:
    docs = [
        "invoice billing for freelancers app",
        "billing and invoice reminders app",
        "invoice tracking billing app",
        "tutoring for students app",
        "students exam tutoring app",
        "flashcards for students exam app",
    ]
    labels = [0, 0, 0, 1, 1, 1]
    words = distinctive_words(docs, labels, 2, top=3, min_cards=2)
    assert set(words[0][:2]) == {"invoice", "billing"}
    assert set(words[1][:2]) == {"students", "exam"} or words[1][0] == "students"
    # "app" is in every doc and is a stop word: never part of a name.
    assert all("app" not in w for w in words)


def test_min_cards_filters_rare_words() -> None:
    words = distinctive_words(["alpha beta", "alpha gamma"], [0, 0], 1, top=5, min_cards=2)
    assert words == [["alpha"]]


def test_lengths_must_match() -> None:
    with pytest.raises(ValueError):
        distinctive_words(["a"], [0, 0], 1, top=3, min_cards=1)


def test_names_are_unique() -> None:
    names = niche_names(
        [["ai", "agents", "llm", "coding"], ["ai", "agents", "llm", "voice"], []], 3
    )
    assert names == ["ai / agents / llm", "ai / agents / llm / voice", "niche 3"]


def test_plural_repeats_are_dropped() -> None:
    docs = ["agents agent coding"] * 3 + ["cats dogs"] * 3
    words = distinctive_words(docs, [0, 0, 0, 1, 1, 1], 2, top=3, min_cards=2)
    assert len({w.rstrip("s") for w in words[0]}) == len(words[0])
