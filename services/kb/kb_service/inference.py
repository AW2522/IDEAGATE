"""The two small models of the knowledge base, run on the CPU with ONNX Runtime (ADR 0008).

- Embedder (bge-small-en-v1.5): turns a text into 384 numbers so that texts with similar
  meaning get similar numbers. Search compares a query's numbers with every chunk's.
- Reranker (ms-marco-MiniLM-L6-v2): reads a query and a passage *together* and scores how
  well the passage answers it. Slower than comparing numbers, so it only re-orders the
  best ~30 candidates, but much more accurate.

Both sit behind small interfaces, so tests can use fast stand-ins (HashEmbedder,
OverlapReranker) and production uses the real models baked into the image.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort
from tokenizers import Encoding, Tokenizer

EMBEDDING_DIM = 384
EMBEDDER_NAME = "bge-small-en-v1.5"
RERANKER_NAME = "ms-marco-MiniLM-L6-v2"
# bge-small expects this instruction in front of a search query (not in front of passages).
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    name: str

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    name: str

    def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


def _session(path: Path, threads: int) -> ort.InferenceSession:
    ort.disable_telemetry_events()  # no usage data leaves the pod
    options = ort.SessionOptions()
    # Few threads: the node is shared with every other pod.
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    # No memory arena: by default ONNX Runtime keeps the memory of its largest batch
    # reserved. Measured with both models after a few searches: 863 MB with the arena,
    # 504 MB without, for a ~30% slower embedding of large batches. RAM is the scarcest
    # resource on the laptop cluster (ADR 0008), so memory wins.
    options.enable_cpu_mem_arena = False
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def _tokenizer(path: Path, max_tokens: int) -> Tokenizer:
    tokenizer = Tokenizer.from_file(str(path))
    tokenizer.enable_truncation(max_length=max_tokens)
    tokenizer.enable_padding()
    return tokenizer


def _inputs(encodings: Sequence[Encoding]) -> dict[str, np.ndarray]:
    return {
        "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
        "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
        "token_type_ids": np.array([e.type_ids for e in encodings], dtype=np.int64),
    }


class OnnxEmbedder:
    name = EMBEDDER_NAME

    def __init__(
        self, models_dir: Path, *, threads: int = 2, max_tokens: int = 256, batch: int = 32
    ) -> None:
        folder = models_dir / EMBEDDER_NAME
        self.session = _session(folder / "onnx" / "model.onnx", threads)
        self.tokenizer = _tokenizer(folder / "tokenizer.json", max_tokens)
        self.batch = batch

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        # A batch is padded to its longest text, so texts of similar length are batched
        # together (measured: twice as fast on real chunks), then put back in order.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        vectors: list[list[float]] = [[] for _ in texts]
        for start in range(0, len(order), self.batch):
            positions = order[start : start + self.batch]
            encodings = self.tokenizer.encode_batch([texts[i] for i in positions])
            hidden = self.session.run(["last_hidden_state"], _inputs(encodings))[0]
            cls = hidden[:, 0, :]  # bge uses the first token's vector for the whole text
            cls = cls / np.linalg.norm(cls, axis=1, keepdims=True)
            for position, vector in zip(positions, cls.astype(float).tolist(), strict=True):
                vectors[position] = vector
        return vectors

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([QUERY_INSTRUCTION + text])[0]


class OnnxReranker:
    name = RERANKER_NAME

    def __init__(
        self, models_dir: Path, *, threads: int = 2, max_tokens: int = 320, batch: int = 8
    ) -> None:
        folder = models_dir / RERANKER_NAME
        self.session = _session(folder / "onnx" / "model.onnx", threads)
        self.tokenizer = _tokenizer(folder / "tokenizer.json", max_tokens)
        self.batch = batch

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        # Same length-sorted batching as the embedder: less padding, same scores.
        order = sorted(range(len(passages)), key=lambda i: len(passages[i]))
        scores = [0.0] * len(passages)
        for start in range(0, len(order), self.batch):
            positions = order[start : start + self.batch]
            encodings = self.tokenizer.encode_batch([(query, passages[i]) for i in positions])
            logits = self.session.run(["logits"], _inputs(encodings))[0]
            for position, value in zip(positions, logits[:, 0], strict=True):
                scores[position] = float(value)
        return scores


# ------------------------------------------------------------ test stand-ins

_WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class HashEmbedder:
    """Deterministic stand-in: each word adds 1 at a position chosen by its hash. Texts
    sharing words get similar vectors, which is enough to test the search plumbing."""

    name = "hash-embedder-test"

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_DIM
        for word in words(text):
            slot = int(hashlib.md5(word.encode(), usedforsecurity=False).hexdigest()[:8], 16)
            vector[slot % EMBEDDING_DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class OverlapReranker:
    """Deterministic stand-in: the share of the query's words found in the passage."""

    name = "overlap-reranker-test"

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        asked = set(words(query))
        return [len(asked & set(words(p))) / (len(asked) or 1) for p in passages]
