from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from connector_kit.capabilities.trees import FakeEmbedder, NodeIndex, Tree, check, cut

PRODUCTS = [
    "Samsung refrigerators 300 l",
    "LG refrigerators no frost",
    "Bosch dishwashers 60 cm",
    "Sony televisions 55 inch",
    "Hisense televisions 4k",
    "Nokia mobile phones dual sim",
]


def test_fake_embedder_is_deterministic() -> None:
    a, b = FakeEmbedder(32), FakeEmbedder(32)
    assert np.array_equal(a.embed(["red hat"]), b.embed(["red hat"]))
    assert a.embed(["red hat", ""]).shape == (2, 32)


def test_candidates_find_the_matching_node(tree: Tree) -> None:
    index = NodeIndex(tree, FakeEmbedder(512))
    cands = index.candidates(PRODUCTS, k=3)
    assert [c[0].id for c in cands] == ["hg-1-1-1", "hg-1-1-1", "hg-1-1-3", "el-1-1", "el-1-1", "el-2-1-1"]
    assert all(len(c) == 3 for c in cands)
    assert cands[0][0].score >= cands[0][1].score >= cands[0][2].score
    assert len(index.candidates(["x"], k=100)[0]) == len(tree)
    with pytest.raises(ValueError):
        index.candidates(["x"], k=0)


def test_node_and_query_vectors_are_cached(tmp_path: Path, tree: Tree) -> None:
    emb = FakeEmbedder(64)
    first = NodeIndex(tree, emb, tmp_path, batch=5)
    built = emb.texts_embedded
    assert built == len(tree)
    first.candidates(PRODUCTS + PRODUCTS[:2])
    assert emb.texts_embedded == built + len(PRODUCTS)

    emb2 = FakeEmbedder(64)
    second = NodeIndex(tree, emb2, tmp_path, batch=5)
    second.candidates(PRODUCTS)
    assert emb2.texts_embedded == 0
    assert np.allclose(first._vectors, second._vectors)
    second.candidates(["Philips microwave ovens"])
    assert emb2.texts_embedded == 1


def test_interrupted_build_resumes(tmp_path: Path, tree: Tree) -> None:
    class Flaky(FakeEmbedder):
        def embed(self, texts, *, kind="document"):  # type: ignore[no-untyped-def]
            if self.calls == 2:
                raise RuntimeError("cut off")
            return super().embed(texts, kind=kind)

    with pytest.raises(RuntimeError):
        NodeIndex(tree, Flaky(64), tmp_path, batch=5)
    emb = FakeEmbedder(64)
    index = NodeIndex(tree, emb, tmp_path, batch=5)
    assert emb.texts_embedded == len(tree) - 10
    assert np.allclose(index._vectors, NodeIndex(tree, FakeEmbedder(64), batch=5)._vectors)


def test_changed_tree_rebuilds_the_index(tmp_path: Path, tree: Tree) -> None:
    from connector_kit.capabilities.trees import Node

    NodeIndex(tree, FakeEmbedder(64), tmp_path)
    renamed = Tree(
        [Node(n.id, n.name, n.path.replace("Video", "Moving Pictures"), n.parent, n.level) for n in tree], tree.version
    )
    emb = FakeEmbedder(64)
    NodeIndex(renamed, emb, tmp_path)
    assert emb.texts_embedded == len(tree)


def test_cut_keeps_voted_branches_without_ancestors(tree: Tree) -> None:
    top1 = ["hg-1-1-1", "hg-1-1-3", "el-1-1", "el-1-1", "el-2-1-1", "hg-1", None]
    c = cut(tree, top1, level=2, min_votes=2)
    assert c.branches == ("el-1-1", "hg-1-1")
    assert dict(c.votes) == {"hg-1-1": 2, "el-1-1": 2, "el-2-1": 1}
    assert c.above_level == 1
    assert c.nodes == {"hg-1-1", "hg-1-1-1", "hg-1-1-2", "hg-1-1-3", "el-1-1"}
    assert "hg-1" not in c and "el-1" not in c
    assert c.values(tree)[0] == "Electronics > Video > Televisions"


def test_include_adds_branches_by_id_or_path(tree: Tree) -> None:
    c = cut(tree, ["el-1-1"], min_votes=1, include=["Home & Garden > Lawn & Garden > Gardening", "el-2-1"])
    assert c.branches == ("el-1-1", "el-2-1", "hg-2-1")
    assert c.included == ("hg-2-1", "el-2-1")
    assert {"hg-2-1-1", "el-2-1-1"} <= c.nodes
    with pytest.raises(ValueError, match="include: 'Garden Hose'"):
        cut(tree, [], include=["Garden Hose"])
    with pytest.raises(ValueError, match="top1: 'zz-9'"):
        cut(tree, ["zz-9"])


def test_check_answers_against_the_cut(tree: Tree) -> None:
    c = cut(tree, ["hg-1-1-1", "hg-1-1-2"])
    hit = check(tree, "home & garden > kitchen & dining > kitchen appliances > refrigerators", c)
    assert (hit.status, hit.id) == ("in_cut", "hg-1-1-1")
    above = check(tree, "Home & Garden > Kitchen & Dining", c)
    assert (above.status, above.path) == ("in_tree", "Home & Garden > Kitchen & Dining")
    assert check(tree, "el-1-1", c).status == "in_tree"
    assert check(tree, "el-1-1").status == "in_tree"
    assert check(tree, "Other", c).status == "unknown" and check(tree, "Other", c).node is None
