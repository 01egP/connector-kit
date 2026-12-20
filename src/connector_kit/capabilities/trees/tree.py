"""The tree: nodes with ids, names, full paths and levels; loading the Shopify product taxonomy."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

SEPARATOR = " > "
"""Separator of levels in a full path, as in the Shopify taxonomy: `Home & Garden > Kitchen & Dining`."""

COMPACT_FORMAT = 1


@dataclass(frozen=True)
class Node:
    """One node. `level` 0 is a root. Inner nodes are valid answers too, not only leaves."""

    id: str
    name: str
    path: str
    parent: str | None
    level: int


def _path_key(path: str) -> str:
    """Case and spacing around separators do not matter when a path is looked up."""
    return SEPARATOR.join(part.strip() for part in path.casefold().split(">"))


class Tree:
    """Nodes by id, with children, ancestors, subtrees and lookup by id or full path."""

    def __init__(self, nodes: Iterable[Node], version: str, source: str = "") -> None:
        self.version = version
        self.source = source
        self._nodes: dict[str, Node] = {}
        for node in nodes:
            if node.id in self._nodes:
                raise ValueError(f"duplicate node id '{node.id}'")
            self._nodes[node.id] = node
        self._children: dict[str | None, list[str]] = {}
        for node in self._nodes.values():
            if node.parent is not None and node.parent not in self._nodes:
                raise ValueError(f"node '{node.id}' has an unknown parent '{node.parent}'")
            self._children.setdefault(node.parent, []).append(node.id)
        for kids in self._children.values():
            kids.sort()
        self._by_path: dict[str, str | None] = {}
        for node in self._nodes.values():
            key = _path_key(node.path)
            # A path shared by two nodes cannot be resolved; it is kept as ambiguous.
            self._by_path[key] = None if key in self._by_path else node.id
        self._ids = sorted(self._nodes)

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, node_id: object) -> bool:
        return node_id in self._nodes

    def __iter__(self) -> Iterator[Node]:
        return (self._nodes[i] for i in self._ids)

    def ids(self) -> list[str]:
        """All node ids, sorted. This order is the row order of an embedding index."""
        return list(self._ids)

    def node(self, node_id: str) -> Node:
        try:
            return self._nodes[node_id]
        except KeyError:
            raise KeyError(f"unknown node id '{node_id}'") from None

    def roots(self) -> list[str]:
        return list(self._children.get(None, []))

    def children(self, node_id: str) -> list[str]:
        self.node(node_id)
        return list(self._children.get(node_id, []))

    def is_leaf(self, node_id: str) -> bool:
        return not self._children.get(self.node(node_id).id)

    def ancestors(self, node_id: str) -> list[str]:
        """Ancestors of a node, the nearest first, without the node itself."""
        out = []
        parent = self.node(node_id).parent
        while parent is not None:
            out.append(parent)
            parent = self._nodes[parent].parent
        return out

    def ancestor_at(self, node_id: str, level: int) -> str | None:
        """The node itself or its ancestor at `level`; None when the node is above that level."""
        node = self.node(node_id)
        if node.level < level:
            return None
        while node.level > level:
            assert node.parent is not None
            node = self._nodes[node.parent]
        return node.id

    def subtree(self, node_id: str) -> set[str]:
        """The node and everything below it."""
        out, stack = set(), [self.node(node_id).id]
        while stack:
            current = stack.pop()
            out.add(current)
            stack.extend(self._children.get(current, ()))
        return out

    def find(self, value: str) -> Node | None:
        """A node by short id, by Shopify gid (`gid://shopify/TaxonomyCategory/<id>`) or by full path."""
        value = value.strip()
        if not value:
            return None
        short = value.rsplit("/", 1)[-1] if value.startswith("gid://") else value
        if short in self._nodes:
            return self._nodes[short]
        node_id = self._by_path.get(_path_key(value))
        return self._nodes[node_id] if node_id else None

    # -- compact form, cached in a work dir

    def save(self, path: Path) -> None:
        data = {
            "format": COMPACT_FORMAT,
            "version": self.version,
            "source": self.source,
            "nodes": [[n.id, n.name, n.path, n.parent, n.level] for n in self],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> Tree:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") != COMPACT_FORMAT:
            raise ValueError(f"{path}: not a compact tree of format {COMPACT_FORMAT}")
        nodes = (Node(i, name, p, parent, level) for i, name, p, parent, level in data["nodes"])
        return cls(nodes, data["version"], data.get("source", ""))


def _short_id(gid: str) -> str:
    return gid.rsplit("/", 1)[-1]


def _read_json(path: Path) -> object:
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def _parse_shopify(data: object, path: Path, digest: str) -> Tree:
    if not isinstance(data, dict) or not isinstance(data.get("verticals"), list):
        raise ValueError(f"{path}: not a Shopify taxonomy release file (no 'verticals' list)")
    nodes = []
    for vertical in data["verticals"]:
        for c in vertical.get("categories", ()):
            try:
                parent = c.get("parent_id")
                nodes.append(
                    Node(
                        id=_short_id(c["id"]),
                        name=c["name"],
                        path=c["full_name"],
                        parent=_short_id(parent) if parent else None,
                        level=int(c["level"]),
                    )
                )
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError(f"{path}: a category without id, name, full_name or level: {e}") from None
    if not nodes:
        raise ValueError(f"{path}: the taxonomy has no categories")
    version = str(data.get("version") or f"sha256-{digest[:12]}")
    return Tree(nodes, version, source=path.name)


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(text: str) -> str:
    """A string usable in a file name."""
    return _SAFE.sub("_", text).strip("_") or "_"


def load_shopify(path: Path | str, cache_dir: Path | str | None = None) -> Tree:
    """Read the Shopify product taxonomy release file (`categories.json`, plain or gzipped).

    Every category becomes a node: the tail of its gid is the id (`hg-11-7-41`), `full_name` is the path.
    With `cache_dir`, a compact form keyed by the file content is kept there and read next time.
    """
    path = Path(path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    cached = Path(cache_dir) / f"tree__shopify__{digest[:16]}.json" if cache_dir is not None else None
    if cached is not None and cached.is_file():
        return Tree.load(cached)
    try:
        data = _read_json(path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f"{path}: cannot read the taxonomy: {e}") from None
    tree = _parse_shopify(data, path, digest)
    if cached is not None:
        tree.save(cached)
    return tree
