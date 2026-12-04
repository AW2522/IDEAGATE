"""Download the knowledge base's two models, pinned and checked (ADR 0008).

Each file is fetched from an exact Hugging Face commit and must match its sha256, so a
changed or tampered model fails the build instead of silently changing search results.
Used by the kb Dockerfile (models are baked into the image: pods never download), by CI's
retrieval quality gate and by developers. Standard library only.

    python scripts/fetch_models.py <folder>      downloads what is missing or wrong

<folder> is a plain folder name (letters, digits, ".", "_", "-"), created in the current
directory: e.g. `.models` (CI, developers) or `models` run from `/` (the Dockerfile).
"""

from __future__ import annotations

import hashlib
import re
import sys
import urllib.request
from pathlib import Path

# name -> (Hugging Face repository, commit, {file: sha256})
MODELS: dict[str, tuple[str, str, dict[str, str]]] = {
    # Embeddings: 384 numbers per text, MIT licence.
    "bge-small-en-v1.5": (
        "BAAI/bge-small-en-v1.5",
        "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        {
            "onnx/model.onnx": "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
            "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        },
    ),
    # Reranker: reads query and passage together, Apache-2.0 licence.
    "ms-marco-MiniLM-L6-v2": (
        "cross-encoder/ms-marco-MiniLM-L6-v2",
        "233902d25c440f23af6f7d6e94d2946bac0bee0a",
        {
            "onnx/model.onnx": "5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a",
            "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        },
    ),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(directory: Path) -> None:
    for name, (repo, commit, files) in MODELS.items():
        for file, expected in files.items():
            target = directory / name / file
            if target.exists() and _sha256(target) == expected:
                print(f"ok        {name}/{file}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://huggingface.co/{repo}/resolve/{commit}/{file}"
            partial = target.with_name(target.name + ".partial")
            print(f"download  {name}/{file}")
            with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as out:
                for block in iter(lambda: response.read(1 << 20), b""):
                    out.write(block)
            actual = _sha256(partial)
            if actual != expected:
                partial.unlink()
                raise SystemExit(f"checksum mismatch for {name}/{file}: {actual}")
            partial.replace(target)


_FOLDER = re.compile(r"[A-Za-z0-9._-]{1,64}")


def output_dir(folder: str) -> Path:
    """Only a folder name in the current directory: no paths, no `..`."""
    if not _FOLDER.fullmatch(folder) or set(folder) == {"."}:
        raise SystemExit(f"not a plain folder name: {folder!r}")
    base = Path.cwd().resolve()
    target = (base / folder).resolve()
    if target.parent != base:
        raise SystemExit(f"not a plain folder name: {folder!r}")
    return target


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    fetch(output_dir(sys.argv[1]))
