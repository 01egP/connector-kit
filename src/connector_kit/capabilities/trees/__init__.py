"""trees: large value trees (taxonomies): candidates by embeddings, a cut of branches, checks.

Self-contained: imports nothing from `connector_kit`, has its own types and its own `Embedder` protocol.
It is the border of a future separate package; see README.md here.
"""

from .cuts import Cut, Lookup, Status, check, cut
from .embedders import KNOWN_PREFIXES, Embedder, EmbedderError, FakeEmbedder, Kind, OllamaEmbedder
from .index import Candidate, NodeIndex
from .tree import SEPARATOR, Node, Tree, load_shopify

__all__ = [
    "KNOWN_PREFIXES",
    "SEPARATOR",
    "Candidate",
    "Cut",
    "Embedder",
    "EmbedderError",
    "FakeEmbedder",
    "Kind",
    "Lookup",
    "Node",
    "NodeIndex",
    "OllamaEmbedder",
    "Status",
    "Tree",
    "check",
    "cut",
    "load_shopify",
]
