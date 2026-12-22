"""Score the categories of a run against `gold.csv`. No network, no key.

    uv run python examples/uci837/score.py                         # your run, in out/
    uv run python examples/uci837/score.py examples/uci837/result  # the published result

A silent error is a category that was written and is wrong: nobody is asked to look at it.
"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path

from connector_kit.capabilities.trees import load_shopify

HERE = Path(__file__).resolve().parent
TAXONOMY = HERE / "data" / "categories.en.json.gz"
CATEGORY = "Product category"


def read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def main(folder: Path) -> None:
    for path in (TAXONOMY, folder / "products_export.csv", folder / "review.csv"):
        if not path.is_file():
            sys.exit(f"not found: {path} (see {HERE / 'README.md'})")
    tree = load_shopify(TAXONOMY)

    def node_id(value: str) -> str | None:
        node = tree.find(value) if value else None
        return node.id if node else None

    gold = {r["handle"]: r["final_id"] for r in read(HERE / "gold.csv")}
    written = {r["URL handle"]: r[CATEGORY] for r in read(folder / "products_export.csv") if r[CATEGORY]}
    review = [r for r in read(folder / "review.csv") if r["field"] == CATEGORY]
    silent = [h for h, value in written.items() if node_id(value) != gold[h]]
    prefilled = sum(node_id(r["prefilled"]) == gold[r["handle"]] for r in review)
    reasons = ", ".join(f"{reason} {n}" for reason, n in Counter(r["reason"] for r in review).most_common())

    print(f"products:            {len(gold)}")
    print(f"category written:    {len(written)}")
    print(f"  correct:           {len(written) - len(silent)}")
    print(f"  silent errors:     {len(silent)}")
    print(f"sent to review:      {len(review)}" + (f" ({reasons})" if reasons else ""))
    print(f"  prefilled correct: {prefilled}")
    for handle in silent:
        print(f"wrong: {handle}: {written[handle]}; gold: {tree.node(gold[handle]).path}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "out")
