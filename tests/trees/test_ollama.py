"""The Ollama embedder against a stand-in HTTP server on 127.0.0.1 (no Ollama, no network).

The live test needs a running Ollama with `mxbai-embed-large`: CONNECTOR_KIT_LIVE=1 uv run pytest -m live
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from connector_kit.capabilities.trees import EmbedderError, OllamaEmbedder


class StandIn(BaseHTTPRequestHandler):
    requests: ClassVar[list[dict]] = []
    missing_model = False

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        StandIn.requests.append({"path": self.path, **body})
        if StandIn.missing_model:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"error":"model \\"x\\" not found, try pulling it first"}')
            return
        out = {"embeddings": [[float(len(t)), 1.0, 0.0] for t in body["input"]]}
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(out).encode())

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[str]:
    StandIn.requests = []
    StandIn.missing_model = False
    httpd = HTTPServer(("127.0.0.1", 0), StandIn)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_batches_and_prefixes(server: str) -> None:
    emb = OllamaEmbedder("mxbai-embed-large", server, batch=2)
    docs = emb.embed(["a", "bb", "ccc"])
    assert docs.shape == (3, 3) and docs.dtype.name == "float32"
    assert [r["input"] for r in StandIn.requests] == [["a", "bb"], ["ccc"]]
    assert StandIn.requests[0] == {"path": "/api/embed", "model": "mxbai-embed-large", "input": ["a", "bb"]}

    emb.embed(["hat"], kind="query")
    assert StandIn.requests[-1]["input"][0].startswith("Represent this sentence for searching relevant passages: ")
    assert emb.name == "ollama__mxbai-embed-large"
    assert OllamaEmbedder("other-model", server).query_prefix == ""


def test_missing_model_says_what_to_pull(server: str) -> None:
    StandIn.missing_model = True
    with pytest.raises(EmbedderError, match="run `ollama pull mxbai-embed-large`"):
        OllamaEmbedder("mxbai-embed-large", server, tries=1).embed(["a"])


def test_unreachable_ollama_is_named() -> None:
    emb = OllamaEmbedder(url="http://127.0.0.1:9", tries=1, timeout=2)
    with pytest.raises(EmbedderError, match=r"cannot reach Ollama at http://127\.0\.0\.1:9"):
        emb.embed(["a"])


@pytest.mark.live
@pytest.mark.skipif(os.environ.get("CONNECTOR_KIT_LIVE") != "1", reason="needs a local Ollama (CONNECTOR_KIT_LIVE=1)")
def test_live_ollama_vectors() -> None:
    emb = OllamaEmbedder()
    rows = emb.embed(["Refrigerators", "Fridges"], kind="document")
    assert rows.shape == (2, 1024)
