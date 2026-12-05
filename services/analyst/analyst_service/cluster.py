"""Clustering card embeddings into niches (M7), in plain numpy.

Embeddings are unit vectors, so similarity is a dot product. Spherical k-means puts each
card in the cluster whose centre (the normalised mean of its cards) is most similar.
The number of clusters k is chosen by the silhouette score: how much closer each card
is to its own cluster than to the next best one (from -1 to 1, higher is better).
Everything is seeded, so the same cards always give the same niches.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

Matrix = npt.NDArray[np.float32]
Labels = npt.NDArray[np.int64]


@dataclass(frozen=True)
class Clusters:
    labels: Labels  # cluster index per card
    centroids: Matrix  # (k, dim), unit rows
    similarity: npt.NDArray[np.float32]  # each card's similarity to its centre
    objective: float  # mean similarity to the centre (higher is tighter)


def normalise(x: Matrix) -> Matrix:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (x / norms).astype(np.float32)


def _init_centroids(x: Matrix, k: int, rng: np.random.Generator) -> Matrix:
    """k-means++: each next centre is picked with probability growing with its distance
    from the centres chosen so far, so the start covers the data."""
    n = x.shape[0]
    chosen = [int(rng.integers(n))]
    dist = 1.0 - x @ x[chosen[0]]
    for _ in range(1, k):
        weights = np.clip(dist, 0, None).astype(np.float64)
        total = weights.sum()
        idx = int(rng.integers(n)) if total <= 0 else int(rng.choice(n, p=weights / total))
        chosen.append(idx)
        dist = np.minimum(dist, 1.0 - x @ x[idx])
    return x[chosen].copy()


def kmeans(x: Matrix, k: int, *, seed: int, restarts: int = 3, max_iter: int = 60) -> Clusters:
    """Best of `restarts` runs of spherical k-means on unit rows `x`."""
    if not 1 <= k <= x.shape[0]:
        raise ValueError(f"k must be between 1 and the number of cards ({x.shape[0]})")
    rng = np.random.default_rng(seed)
    best: Clusters | None = None
    for _ in range(restarts):
        centroids = _init_centroids(x, k, rng)
        labels = np.full(x.shape[0], -1, dtype=np.int64)
        for _ in range(max_iter):
            sims = x @ centroids.T
            new_labels = sims.argmax(axis=1).astype(np.int64)
            if np.array_equal(new_labels, labels):
                break
            labels = new_labels
            for c in range(k):
                members = x[labels == c]
                if len(members) == 0:
                    # An empty cluster restarts at the card worst served by its centre.
                    worst = int(sims.max(axis=1).argmin())
                    centroids[c] = x[worst]
                    labels[worst] = c
                else:
                    centroids[c] = members.sum(axis=0)
            centroids = normalise(centroids)
        sims = x @ centroids.T
        labels = sims.argmax(axis=1).astype(np.int64)
        own = sims[np.arange(x.shape[0]), labels].astype(np.float32)
        result = Clusters(labels, centroids, own, float(own.mean()))
        if best is None or result.objective > best.objective:
            best = result
    assert best is not None
    return best


def silhouette(x: Matrix, labels: Labels, k: int) -> float:
    """Mean silhouette with cosine distance (1 - similarity)."""
    n = x.shape[0]
    if k < 2 or n < 3:
        return 0.0
    distances = 1.0 - (x @ x.T).astype(np.float64)
    one_hot = np.zeros((n, k))
    one_hot[np.arange(n), labels] = 1.0
    sums = distances @ one_hot  # (n, k): total distance to each cluster
    counts = one_hot.sum(axis=0)
    own_count = counts[labels]
    own = sums[np.arange(n), labels] / np.maximum(own_count - 1, 1)
    others = np.where(counts > 0, sums / np.maximum(counts, 1), np.inf)
    others[np.arange(n), labels] = np.inf
    nearest = others.min(axis=1)
    denom = np.maximum(own, nearest)
    scores = np.where((own_count > 1) & (denom > 0), (nearest - own) / denom, 0.0)
    return float(scores.mean())


@dataclass(frozen=True)
class KChoice:
    k: int
    silhouette: float
    clusters: Clusters
    tried: dict[int, float]  # silhouette per k, for the run report


def choose_k(
    x: Matrix,
    ks: Sequence[int],
    *,
    seed: int,
    restarts: int,
    max_iter: int,
    sample: int,
) -> KChoice:
    """Cluster with every k in `ks` and keep the k with the best silhouette, measured on
    the same random sample of cards for every k (a fair comparison, and fast)."""
    usable = [k for k in ks if 2 <= k < x.shape[0]]
    if not usable:
        raise ValueError("not enough cards for any k in the configured range")
    rng = np.random.default_rng(seed)
    idx = rng.choice(x.shape[0], size=min(sample, x.shape[0]), replace=False)
    tried: dict[int, float] = {}
    best: KChoice | None = None
    for k in usable:
        clusters = kmeans(x, k, seed=seed, restarts=restarts, max_iter=max_iter)
        score = silhouette(x[idx], clusters.labels[idx], k)
        tried[k] = round(score, 4)
        if best is None or score > best.silhouette:
            best = KChoice(k, score, clusters, tried)
    assert best is not None
    return KChoice(best.k, best.silhouette, best.clusters, tried)


def new_niche_id(member_card_ids: Sequence[str]) -> str:
    """A new niche's id comes from its cards, so re-running on the same data gives the
    same id (not from a counter or the clock)."""
    digest = hashlib.sha256("|".join(sorted(member_card_ids)).encode()).hexdigest()
    return f"niche_{digest[:8]}"


def match_ids(
    centroids: Matrix,
    previous: Mapping[str, Sequence[float]],
    *,
    min_similarity: float,
) -> dict[int, str]:
    """Give clusters the id of the previous run's niche whose centre is closest, one to
    one, best pairs first, if at least `min_similarity`. Unmatched clusters get no entry
    (they are new niches); unmatched old niches are retired by the caller."""
    if not previous:
        return {}
    old_ids = list(previous)
    old = normalise(np.asarray([previous[i] for i in old_ids], dtype=np.float32))
    sims = centroids @ old.T
    pairs = sorted(
        ((float(sims[c, o]), c, o) for c in range(sims.shape[0]) for o in range(sims.shape[1])),
        reverse=True,
    )
    used_c: set[int] = set()
    used_o: set[int] = set()
    matched: dict[int, str] = {}
    for sim, c, o in pairs:
        if sim < min_similarity:
            break
        if c in used_c or o in used_o:
            continue
        matched[c] = old_ids[o]
        used_c.add(c)
        used_o.add(o)
    return matched
