"""Clustering, the choice of k, and stable niche ids, on synthetic embeddings."""

from __future__ import annotations

import numpy as np
import pytest

from analyst_service.cluster import (
    choose_k,
    kmeans,
    match_ids,
    new_niche_id,
    normalise,
    silhouette,
)


def blobs(k: int, per: int, dim: int = 16, spread: float = 0.05, seed: int = 0) -> np.ndarray:
    """k well separated groups of unit vectors."""
    rng = np.random.default_rng(seed)
    centres = normalise(rng.normal(size=(k, dim)).astype(np.float32))
    points = [c + spread * rng.normal(size=(per, dim)) for c in centres]
    return normalise(np.vstack(points).astype(np.float32))


def test_kmeans_recovers_separated_groups() -> None:
    x = blobs(4, 30)
    result = kmeans(x, 4, seed=1)
    truth = np.repeat(np.arange(4), 30)
    # Each true group maps to exactly one cluster.
    for g in range(4):
        assert len(set(result.labels[truth == g])) == 1
    assert len(set(result.labels)) == 4
    assert result.objective > 0.9
    assert np.allclose(np.linalg.norm(result.centroids, axis=1), 1, atol=1e-5)


def test_kmeans_is_deterministic_with_a_seed() -> None:
    x = blobs(5, 20, spread=0.3)
    a, b = kmeans(x, 5, seed=3), kmeans(x, 5, seed=3)
    assert np.array_equal(a.labels, b.labels)


def test_kmeans_rejects_impossible_k() -> None:
    with pytest.raises(ValueError):
        kmeans(blobs(2, 3), 7, seed=0)


def test_silhouette_is_high_for_clean_clusters_and_low_for_random_labels() -> None:
    x = blobs(3, 40)
    good = silhouette(x, kmeans(x, 3, seed=0).labels, 3)
    rng = np.random.default_rng(0)
    bad = silhouette(x, rng.integers(0, 3, size=len(x)), 3)
    assert good > 0.8
    assert bad < 0.1


def test_choose_k_finds_the_true_number_of_groups() -> None:
    x = blobs(6, 25, spread=0.08)
    choice = choose_k(x, range(3, 10), seed=7, restarts=3, max_iter=60, sample=500)
    assert choice.k == 6
    assert set(choice.tried) == set(range(3, 10))
    assert (
        choice.silhouette == max(choice.tried.values())
        or abs(choice.silhouette - max(choice.tried.values())) < 1e-3
    )


def test_new_ids_depend_only_on_members() -> None:
    a = new_niche_id(["card_b", "card_a"])
    assert a == new_niche_id(["card_a", "card_b"])
    assert a != new_niche_id(["card_a", "card_c"])
    assert a.startswith("niche_") and len(a) == 14


def test_match_ids_keeps_close_niches_one_to_one() -> None:
    old = blobs(3, 1, spread=0.0)  # three unit vectors
    previous = {"niche_aaaaaaaa": old[0].tolist(), "niche_bbbbbbbb": old[1].tolist()}
    # New run: cluster 0 ~ old[1], cluster 1 ~ old[0] (moved slightly), cluster 2 is new.
    moved = normalise(np.vstack([old[1] + 0.01, old[0] + 0.01, old[2]]).astype(np.float32))
    matched = match_ids(moved, previous, min_similarity=0.85)
    assert matched == {0: "niche_bbbbbbbb", 1: "niche_aaaaaaaa"}


def test_match_ids_with_no_history_or_far_centres() -> None:
    x = blobs(2, 1, spread=0.0)
    assert match_ids(x, {}, min_similarity=0.85) == {}
    far = {"niche_cccccccc": (-x[0]).tolist()}
    assert match_ids(x[:1], far, min_similarity=0.85) == {}
