from __future__ import annotations

import json
from pathlib import Path

import pytest

from connector_kit.capabilities.trees import Node, Tree, load_shopify
from tests.trees.conftest import release, write_release


def test_load_shopify_reads_ids_paths_levels(tree: Tree) -> None:
    assert len(tree) == 17
    assert tree.version == "2026-08"
    fridge = tree.node("hg-1-1-1")
    assert fridge == Node(
        "hg-1-1-1",
        "Refrigerators",
        "Home & Garden > Kitchen & Dining > Kitchen Appliances > Refrigerators",
        "hg-1-1",
        3,
    )
    assert tree.roots() == ["el", "hg"]
    assert tree.children("hg-1-1") == ["hg-1-1-1", "hg-1-1-2", "hg-1-1-3"]
    assert tree.ancestors("hg-1-1-1") == ["hg-1-1", "hg-1", "hg"]
    assert tree.is_leaf("hg-1-1-1") and not tree.is_leaf("hg-1")
    assert tree.ids() == sorted(tree.ids())


def test_plain_json_and_gzip_load_the_same(tmp_path: Path, tree: Tree) -> None:
    plain = load_shopify(write_release(tmp_path / "categories.json"))
    assert list(plain) == list(tree)


def test_ancestor_at_and_subtree(tree: Tree) -> None:
    assert tree.ancestor_at("hg-1-1-1", 2) == "hg-1-1"
    assert tree.ancestor_at("hg-1-1", 2) == "hg-1-1"
    assert tree.ancestor_at("hg-1", 2) is None
    assert tree.subtree("hg-1-1") == {"hg-1-1", "hg-1-1-1", "hg-1-1-2", "hg-1-1-3"}


def test_find_by_id_gid_and_path(tree: Tree) -> None:
    assert tree.find("el-1-1").id == "el-1-1"  # type: ignore[union-attr]
    assert tree.find("gid://shopify/TaxonomyCategory/el-1-1").id == "el-1-1"  # type: ignore[union-attr]
    assert tree.find(" electronics >video>  TELEVISIONS ").id == "el-1-1"  # type: ignore[union-attr]
    assert tree.find("Electronics > Televisions") is None
    assert tree.find("") is None
    with pytest.raises(KeyError, match="unknown node id 'nope'"):
        tree.node("nope")


def test_compact_cache_is_reused_and_follows_the_file(tmp_path: Path, taxonomy_file: Path) -> None:
    cache = tmp_path / "work"
    first = load_shopify(taxonomy_file, cache)
    cached = list(cache.glob("tree__shopify__*.json"))
    assert len(cached) == 1
    assert list(Tree.load(cached[0])) == list(first)

    data = release()
    data["verticals"][1]["categories"][1]["name"] = "Moving Pictures"
    write_release(taxonomy_file, data)
    second = load_shopify(taxonomy_file, cache)
    assert second.node("el-1").name == "Moving Pictures"
    assert len(list(cache.glob("tree__shopify__*.json"))) == 2


def test_version_falls_back_to_content_hash(tmp_path: Path) -> None:
    tree = load_shopify(write_release(tmp_path / "t.json", release(version=None)))
    assert tree.version.startswith("sha256-")


def test_bad_files_are_named(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(ValueError, match="cannot read the taxonomy"):
        load_shopify(bad)
    bad.write_text(json.dumps({"something": []}))
    with pytest.raises(ValueError, match="no 'verticals' list"):
        load_shopify(bad)
    data = release()
    data["verticals"][0]["categories"][1]["parent_id"] = "gid://shopify/TaxonomyCategory/zz"
    with pytest.raises(ValueError, match="unknown parent 'zz'"):
        load_shopify(write_release(tmp_path / "orphan.json", data))
