"""Embedding index of a tree's nodes, query cache, and top-k candidates by cosine similarity.

Files in the cache dir (float32 rows, normalized, appended in batches so an interrupted build resumes):
  nodes__<tree version>__<embedder>.f32 + .json   one row per node, in `Tree.ids()` order
  queries__<embedder>.f32 + .json                 one row per distinct query text, keyed by its hash
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .embedders import Embedder, EmbedderError
from .tree import Tree, safe_name

Progress = Callable[[int, int], None]
"""Called with (done, total) after every batch of an index build."""


@dataclass(frozen=True)
class Candidate:
    id: str
    path: str
    score: float


def _normalize(rows: np.ndarray) -> np.ndarray:
    rows = np.asarray(rows, dtype=np.float32)
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return rows / norms


def _text_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


class _RowFile:
    """An append-only float32 matrix on disk with a small JSON sidecar."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.meta_path = path.with_suffix(".json")

    def read_meta(self) -> dict | None:
        if not self.meta_path.is_file() or not self.path.is_file():
            return None
        try:
            return json.loads(self.meta_path.read_text())
        except json.JSONDecodeError:
            return None

    def read(self, rows: int, dim: int) -> np.ndarray:
        data = np.fromfile(self.path, dtype=np.float32, count=rows * dim)
        if data.size != rows * dim:
            raise ValueError(f"{self.path}: shorter than its metadata says")
        return data.reshape(rows, dim)

    def reset(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(b"")
        self.meta_path.unlink(missing_ok=True)

    def truncate(self, rows: int, dim: int) -> None:
        """Drop bytes past `rows` (a batch written before its metadata, then interrupted)."""
        with open(self.path, "r+b") as f:
            f.truncate(rows * dim * 4)

    def append(self, rows: np.ndarray, meta: dict) -> None:
        with open(self.path, "ab") as f:
            np.ascontiguousarray(rows, dtype=np.float32).tofile(f)
        tmp = self.meta_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(meta))
        tmp.replace(self.meta_path)


class NodeIndex:
    """Vectors of every node of `tree` (text = the node's full path), then queries against them.

    With `cache_dir` the node vectors are kept on disk keyed by (tree version, embedder name) and a build
    resumes where it stopped; query vectors are kept by text hash. Without it everything stays in memory.
    """

    def __init__(
        self,
        tree: Tree,
        embedder: Embedder,
        cache_dir: Path | str | None = None,
        *,
        batch: int = 256,
        progress: Progress | None = None,
    ) -> None:
        self.tree = tree
        self.embedder = embedder
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.batch = batch
        self._ids = tree.ids()
        self._paths = [tree.node(i).path for i in self._ids]
        lines = "\n".join(f"{i}\t{p}" for i, p in zip(self._ids, self._paths, strict=True))
        self._fingerprint = hashlib.sha256(lines.encode()).hexdigest()[:16]
        self._vectors = self._build(progress)
        self._queries: dict[str, np.ndarray] = {}
        self._query_file = (
            _RowFile(self.cache_dir / f"queries__{safe_name(embedder.name)}.f32") if self.cache_dir else None
        )
        self._query_keys: list[str] = []
        self._load_queries()

    @property
    def dim(self) -> int:
        return int(self._vectors.shape[1])

    def _embed(self, texts: Sequence[str], kind: str) -> np.ndarray:
        rows = self.embedder.embed(list(texts), kind=kind)  # type: ignore[arg-type]
        if rows.ndim != 2 or rows.shape[0] != len(texts):
            raise EmbedderError(f"embedder '{self.embedder.name}' returned {rows.shape} for {len(texts)} texts")
        return _normalize(rows)

    # -- nodes

    def _build(self, progress: Progress | None) -> np.ndarray:
        total = len(self._ids)
        if self.cache_dir is None:
            parts = [self._embed(self._paths[i : i + self.batch], "document") for i in range(0, total, self.batch)]
            return np.vstack(parts) if parts else np.zeros((0, 0), dtype=np.float32)

        stem = f"nodes__{safe_name(self.tree.version)}__{safe_name(self.embedder.name)}"
        store = _RowFile(self.cache_dir / f"{stem}.f32")
        meta = store.read_meta()
        if meta is None or meta.get("fingerprint") != self._fingerprint or meta.get("rows", 0) > total:
            store.reset()
            done, dim = 0, None
        else:
            done, dim = int(meta["rows"]), meta.get("dim")
            if dim:
                store.truncate(done, dim)
        while done < total:
            rows = self._embed(self._paths[done : done + self.batch], "document")
            dim = dim or int(rows.shape[1])
            if rows.shape[1] != dim:
                raise EmbedderError(
                    f"embedder '{self.embedder.name}' changed its vector size: {rows.shape[1]} != {dim}"
                )
            done += rows.shape[0]
            store.append(
                rows,
                {"rows": done, "dim": dim, "fingerprint": self._fingerprint, "embedder": self.embedder.name},
            )
            if progress:
                progress(done, total)
        assert dim is not None
        return store.read(total, dim)

    # -- queries

    def _load_queries(self) -> None:
        if self._query_file is None:
            return
        meta = self._query_file.read_meta()
        if meta is None or meta.get("dim") != self.dim:
            self._query_file.reset()
            return
        keys = meta.get("keys", [])
        self._query_file.truncate(len(keys), self.dim)
        rows = self._query_file.read(len(keys), self.dim)
        self._query_keys = list(keys)
        self._queries = {k: rows[n] for n, k in enumerate(keys)}

    def embed_queries(self, texts: Sequence[str]) -> np.ndarray:
        """Normalized query vectors, embedding only texts not seen before."""
        keys = [_text_key(t) for t in texts]
        missing: dict[str, str] = {}
        for key, text in zip(keys, texts, strict=True):
            if key not in self._queries and key not in missing:
                missing[key] = text
        items = list(missing.items())
        for start in range(0, len(items), self.batch):
            chunk = items[start : start + self.batch]
            rows = self._embed([t for _, t in chunk], "query")
            if rows.shape[1] != self.dim:
                raise EmbedderError(f"query vectors have size {rows.shape[1]}, node vectors {self.dim}")
            for (key, _), row in zip(chunk, rows, strict=True):
                self._queries[key] = row
            if self._query_file is not None:
                self._query_keys.extend(k for k, _ in chunk)
                self._query_file.append(
                    rows, {"dim": self.dim, "embedder": self.embedder.name, "keys": self._query_keys}
                )
        if not keys:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self._queries[k] for k in keys])

    def candidates(self, texts: Sequence[str], k: int = 20) -> list[list[Candidate]]:
        """The `k` nodes closest to each text, best first; equal scores are ordered by node id."""
        if k < 1:
            raise ValueError("k must be at least 1")
        queries = self.embed_queries(texts)
        k = min(k, len(self._ids))
        out: list[list[Candidate]] = []
        for start in range(0, len(queries), 256):
            scores = queries[start : start + 256] @ self._vectors.T
            for row in scores:
                top = np.argpartition(-row, k - 1)[:k] if k < len(row) else np.arange(len(row))
                top = top[np.lexsort((top, -row[top]))]
                out.append([Candidate(self._ids[j], self._paths[j], float(row[j])) for j in top])
        return out
