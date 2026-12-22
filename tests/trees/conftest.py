"""A toy Shopify taxonomy in the release file shape. These tests import only `trees`."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from connector_kit.capabilities.trees import Tree, load_shopify

GID = "gid://shopify/TaxonomyCategory/"

# (id, name, parent id)
NODES = [
    ("hg", "Home & Garden", None),
    ("hg-1", "Kitchen & Dining", "hg"),
    ("hg-1-1", "Kitchen Appliances", "hg-1"),
    ("hg-1-1-1", "Refrigerators", "hg-1-1"),
    ("hg-1-1-2", "Microwave Ovens", "hg-1-1"),
    ("hg-1-1-3", "Dishwashers", "hg-1-1"),
    ("hg-1-2", "Tableware", "hg-1"),
    ("hg-1-2-1", "Drinkware", "hg-1-2"),
    ("hg-2", "Lawn & Garden", "hg"),
    ("hg-2-1", "Gardening", "hg-2"),
    ("hg-2-1-1", "Garden Hoses", "hg-2-1"),
    ("el", "Electronics", None),
    ("el-1", "Video", "el"),
    ("el-1-1", "Televisions", "el-1"),
    ("el-2", "Communications", "el"),
    ("el-2-1", "Telephony", "el-2"),
    ("el-2-1-1", "Mobile Phones", "el-2-1"),
]


def release(version: str | None = "2026-08") -> dict:
    by_id = {i: (name, parent) for i, name, parent in NODES}

    def full(i: str) -> tuple[str, int]:
        names, level, cur = [], -1, i
        while cur:
            names.append(by_id[cur][0])
            cur = by_id[cur][1]
            level += 1
        return " > ".join(reversed(names)), level

    verticals = []
    for root in ("hg", "el"):
        cats = []
        for i, name, parent in NODES:
            if i == root or i.startswith(root + "-"):
                path, level = full(i)
                cats.append(
                    {
                        "id": GID + i,
                        "level": level,
                        "name": name,
                        "full_name": path,
                        "parent_id": GID + parent if parent else None,
                        "attributes": [],
                        "children": [],
                    }
                )
        verticals.append({"name": by_id[root][0], "prefix": root, "categories": cats})
    data: dict = {"verticals": verticals}
    if version:
        data["version"] = version
    return data


def write_release(path: Path, data: dict | None = None) -> Path:
    raw = json.dumps(data or release()).encode()
    path.write_bytes(gzip.compress(raw) if path.suffix == ".gz" else raw)
    return path


@pytest.fixture
def taxonomy_file(tmp_path: Path) -> Path:
    return write_release(tmp_path / "categories.en.json.gz")


@pytest.fixture
def tree(taxonomy_file: Path) -> Tree:
    return load_shopify(taxonomy_file)
