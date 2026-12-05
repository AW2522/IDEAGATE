"""Naming niches from their most distinctive words (class-based TF-IDF).

A word scores high for a niche when many of the niche's cards use it (share of cards)
and few cards elsewhere do (log of the inverse document frequency). Words every niche
uses ("app", "platform") score low everywhere, so names describe what is special.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

_WORD = re.compile(r"[a-z][a-z0-9+#]*(?:[.-][a-z0-9]+)*")

# Common English words plus words that describe almost any product or launch post.
STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are as at be because been
    before being below between both but by can could did do does doing down during each
    few for from further get gets got had has have having he her here hers him his how i
    if in into is it its itself just let like make makes making me more most my no nor not
    now of off on once only or other our ours out over own same she should so some such
    than that the their them then there these they this those through to too under until
    up very was we were what when where which while who whom why will with without would
    you your yours via per etc using use used uses one two new first way ways get every
    many much need needs want lets allows allow across within without based simple easy
    fast better best free open source app apps application applications platform platforms
    tool tools software service services solution solutions product products company
    companies startup startups build builds building built help helps helping team teams
    people users user customers customer businesses business work works working made
    show hn ask yc github repo repository project projects launch launched launching
    today day time year years world everything anything someone something thing things
    powered online web website site full end real data across around well even still
    lot lots small large big great good right next home key core keep keeps run runs
    http https www com org io html
    """.split()
)


def tokens(text: str) -> set[str]:
    """Distinct useful words of a text (lower case, no stop words, no numbers)."""
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in STOPWORDS}


def distinctive_words(
    docs: Sequence[str],
    labels: Sequence[int],
    k: int,
    *,
    top: int,
    min_cards: int,
) -> list[list[str]]:
    """For each cluster 0..k-1, its `top` most distinctive words, best first."""
    if len(docs) != len(labels):
        raise ValueError("docs and labels must have the same length")
    doc_freq: Counter[str] = Counter()
    cluster_freq: list[Counter[str]] = [Counter() for _ in range(k)]
    sizes = [0] * k
    for text, label in zip(docs, labels, strict=True):
        words = tokens(text)
        doc_freq.update(words)
        cluster_freq[label].update(words)
        sizes[label] += 1
    total = len(docs)
    result: list[list[str]] = []
    for c in range(k):
        scored = sorted(
            (
                (count / sizes[c]) * math.log(1 + total / doc_freq[word]),
                word,
            )
            for word, count in cluster_freq[c].items()
            if count >= min_cards
        )
        best: list[str] = []
        stems: set[str] = set()
        for _, word in reversed(scored):
            stem = _stem(word)
            if stem not in stems:  # "agents" and "agent" are one word in a name
                stems.add(stem)
                best.append(word)
            if len(best) == top:
                break
        result.append(best)
    return result


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def niche_names(keywords: Sequence[Sequence[str]], words: int) -> list[str]:
    """'word1 / word2 / word3' per niche; a name already taken gets one more word."""
    names: list[str] = []
    taken: set[str] = set()
    for i, kw in enumerate(keywords):
        n = words
        name = " / ".join(kw[:n]) if kw else f"niche {i + 1}"
        while name in taken and n < len(kw):
            n += 1
            name = " / ".join(kw[:n])
        if name in taken:
            name = f"{name} ({i + 1})"
        taken.add(name)
        names.append(name)
    return names
