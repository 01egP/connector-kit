"""A cut: the few branches of a big tree that a price list actually touches, and checks against it.

The cut is what a model chooses from instead of the whole tree. Its values are every node inside the kept
branches, **without their ancestors**: an answer above a branch root is never in the cut, so a model that
cannot place an item precisely lands outside the list and the item goes to review.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from .tree import Node, Tree

Status = Literal["in_cut", "in_tree", "unknown"]


@dataclass(frozen=True)
class Cut:
    level: int
    min_votes: int
    branches: tuple[str, ...]
    """Roots of the kept branches, sorted by id."""
    votes: tuple[tuple[str, int], ...]
    """Top-1 votes per branch at `level`, for every branch that got any (kept or not), most votes first."""
    included: tuple[str, ...]
    """Branch roots added by `include`, as ids."""
    above_level: int
    """Texts whose top-1 node sits above `level`, so they voted for no branch."""
    nodes: frozenset[str]

    def __contains__(self, node_id: object) -> bool:
        return node_id in self.nodes

    def __len__(self) -> int:
        return len(self.nodes)

    def values(self, tree: Tree) -> list[str]:
        """Full paths of every node in the cut, sorted: the value list for a model."""
        return sorted(tree.node(i).path for i in self.nodes)


def _resolve(tree: Tree, value: str, what: str) -> Node:
    node = tree.find(value)
    if node is None:
        raise ValueError(f"{what}: '{value}' is neither a node id nor a full path of the tree")
    return node


def cut(
    tree: Tree,
    top1: Iterable[str | None],
    *,
    level: int = 2,
    min_votes: int = 2,
    include: Sequence[str] = (),
) -> Cut:
    """Keep the branches at `level` that got at least `min_votes` top-1 votes, plus `include` (ids or paths).

    `top1` holds the best candidate id of every text (None for a text without one). Defaults are the measured
    ones: level 2, two votes.
    """
    if level < 0 or min_votes < 1:
        raise ValueError("level must be >= 0 and min_votes >= 1")
    votes: Counter[str] = Counter()
    above = 0
    for node_id in top1:
        if node_id is None:
            continue
        branch = tree.ancestor_at(_resolve(tree, node_id, "top1").id, level)
        if branch is None:
            above += 1
        else:
            votes[branch] += 1
    kept = {b for b, v in votes.items() if v >= min_votes}
    included = tuple(dict.fromkeys(_resolve(tree, v, "include").id for v in include))
    roots = kept | set(included)
    nodes: set[str] = set()
    for root in roots:
        nodes |= tree.subtree(root)
    return Cut(
        level=level,
        min_votes=min_votes,
        branches=tuple(sorted(roots)),
        votes=tuple(sorted(votes.items(), key=lambda bv: (-bv[1], bv[0]))),
        included=included,
        above_level=above,
        nodes=frozenset(nodes),
    )


@dataclass(frozen=True)
class Lookup:
    status: Status
    node: Node | None

    @property
    def id(self) -> str | None:
        return self.node.id if self.node else None

    @property
    def path(self) -> str | None:
        return self.node.path if self.node else None


def check(tree: Tree, value: str, cut: Cut | None = None) -> Lookup:
    """Where an answer (id, gid or full path) stands: `in_cut`, `in_tree` (valid, outside the cut) or `unknown`."""
    node = tree.find(value)
    if node is None:
        return Lookup("unknown", None)
    if cut is not None and node.id in cut:
        return Lookup("in_cut", node)
    return Lookup("in_tree", node)
