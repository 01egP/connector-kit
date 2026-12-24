"""Embedders: text in, float32 vectors out. `ollama` talks to a local Ollama; `fake` is for tests."""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Literal, Protocol

import numpy as np

Kind = Literal["query", "document"]

# Prefixes some models were trained with: (query, document).
KNOWN_PREFIXES: dict[str, tuple[str, str]] = {
    "mxbai-embed-large": ("Represent this sentence for searching relevant passages: ", ""),
    "nomic-embed-text": ("search_query: ", "search_document: "),
}


class EmbedderError(RuntimeError):
    """The embedder could not turn texts into vectors."""


class Embedder(Protocol):
    name: str
    """Stable id of the model behind it, part of every cache key."""

    def embed(self, texts: Sequence[str], *, kind: Kind = "document") -> np.ndarray:
        """One row per text, float32, shape (len(texts), dim). Rows need not be normalized."""
        ...


def _prefixes(model: str) -> tuple[str, str]:
    return KNOWN_PREFIXES.get(model.split(":", 1)[0], ("", ""))


class OllamaEmbedder:
    """A local Ollama over HTTP (`POST {url}/api/embed`). Texts never leave the machine."""

    def __init__(
        self,
        model: str = "mxbai-embed-large",
        url: str = "http://127.0.0.1:11434",
        *,
        batch: int = 64,
        timeout: float = 300,
        tries: int = 4,
        query_prefix: str | None = None,
        document_prefix: str | None = None,
    ) -> None:
        self.model = model
        self.url = url.rstrip("/")
        self.batch = batch
        self.timeout = timeout
        self.tries = tries
        known_query, known_document = _prefixes(model)
        self.query_prefix = known_query if query_prefix is None else query_prefix
        self.document_prefix = known_document if document_prefix is None else document_prefix
        self.name = f"ollama__{model}"

    def embed(self, texts: Sequence[str], *, kind: Kind = "document") -> np.ndarray:
        prefix = self.query_prefix if kind == "query" else self.document_prefix
        rows: list[list[float]] = []
        for start in range(0, len(texts), self.batch):
            chunk = [prefix + t for t in texts[start : start + self.batch]]
            vectors = self._post({"model": self.model, "input": chunk}).get("embeddings")
            if not isinstance(vectors, list) or len(vectors) != len(chunk):
                raise EmbedderError(f"Ollama returned {len(vectors or [])} vectors for {len(chunk)} texts")
            rows.extend(vectors)
        if not rows:
            return np.zeros((0, 0), dtype=np.float32)
        return np.asarray(rows, dtype=np.float32)

    def _post(self, body: dict) -> dict:
        data = json.dumps(body).encode()
        endpoint = f"{self.url}/api/embed"
        for attempt in range(self.tries):
            request = urllib.request.Request(endpoint, data=data, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as e:
                message = e.read()[:300].decode(errors="replace")
                if e.code in (429, 500, 502, 503) and attempt < self.tries - 1:
                    time.sleep(2 * (attempt + 1))
                    continue
                if e.code == 404 or "not found" in message:
                    raise EmbedderError(
                        f"Ollama at {self.url} has no model '{self.model}': run `ollama pull {self.model}`"
                    ) from None
                raise EmbedderError(f"Ollama at {self.url}: HTTP {e.code}: {message}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < self.tries - 1:
                    time.sleep(2 * (attempt + 1))
                    continue
                reason = getattr(e, "reason", e)
                raise EmbedderError(
                    f"cannot reach Ollama at {self.url}: {reason} (is `ollama serve` running?)"
                ) from None
        raise AssertionError("unreachable")


_WORD = re.compile(r"[a-z0-9]+")


class FakeEmbedder:
    """Deterministic vectors for tests: the sum of a fixed random vector per word.

    Texts that share words come out close, so candidates behave like a tiny real model. `calls` and
    `texts_embedded` let tests see what a cache saved.
    """

    def __init__(self, dim: int = 64) -> None:
        self.dim = dim
        self.name = f"fake__d{dim}"
        self.calls = 0
        self.texts_embedded = 0
        self._words: dict[str, np.ndarray] = {}

    def _word(self, word: str) -> np.ndarray:
        if word not in self._words:
            seed = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "big")
            self._words[word] = np.random.default_rng(seed).standard_normal(self.dim).astype(np.float32)
        return self._words[word]

    def embed(self, texts: Sequence[str], *, kind: Kind = "document") -> np.ndarray:
        self.calls += 1
        self.texts_embedded += len(texts)
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.lower()):
                out[row] += self._word(word)
        return out
