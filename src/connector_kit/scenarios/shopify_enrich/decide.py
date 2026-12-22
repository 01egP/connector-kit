"""From the models' answers to what is written and what goes to a person. No files, no network.

Category: the models must agree on a value inside the cut; anything else goes to review with a reason, the cell
left as it was. Type and Tags come from the preferred model alone, written when its answer passed every check.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from connector_kit.capabilities import consensus, trees
from connector_kit.core import (
    Answer,
    Answers,
    AnswerValue,
    ReviewItem,
    Verdict,
    VerdictState,
)
from connector_kit.scenarios.shopify_enrich.texts import (
    CATEGORY,
    COLUMNS,
    TAGS,
    TYPE,
    clean_tag,
    tags_cell,
)

OUTSIDE_CUT = "outside_cut"
"""The models agreed on a value that is not in the cut (it cannot happen with an enum list, kept as a guard)."""

HINT_OUTSIDE = "valid in the full taxonomy, not in the cut"

REASONS = (
    VerdictState.DISAGREE.value,
    VerdictState.OTHER_ONE.value,
    VerdictState.OTHER_ALL.value,
    VerdictState.INVALID.value,
    OUTSIDE_CUT,
)


@dataclass(frozen=True)
class Product:
    id: str
    title: str
    writable: Mapping[str, bool]
    """Field -> may this run write its cell (it is empty, or the spec says overwrite)."""


@dataclass
class Decisions:
    updates: dict[str, dict[str, str]] = field(default_factory=dict)
    review: list[ReviewItem] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    reasons: Counter[str] = field(default_factory=Counter)


def where(tree: trees.Tree, value: AnswerValue, cut_nodes: Collection[str]) -> trees.Lookup:
    """`in_cut`, `in_tree` or `unknown` for an answer, against the cut given as a set of node ids."""
    if not isinstance(value, str):
        return trees.Lookup("unknown", None)
    node = tree.find(value)
    if node is None:
        return trees.Lookup("unknown", None)
    return trees.Lookup("in_cut" if node.id in cut_nodes else "in_tree", node)


def category_cell(node: trees.Node, fmt: Literal["path", "id"]) -> str:
    return node.id if fmt == "id" else node.path


def decide(
    products: Sequence[Product],
    sources: Sequence[Answers],
    *,
    prefer: str,
    tree: trees.Tree,
    cut_nodes: Collection[str],
    category_format: Literal["path", "id"],
    max_tags: int,
    answered_only: bool = False,
) -> Decisions:
    """Decide every product. With `answered_only` (a sample), products no model answered are left out."""
    out = Decisions()
    preferred = next(s for s in sources if s.source == prefer)
    if answered_only:
        answered = {a.record_id for s in sources for a in s.items}
        products = [p for p in products if p.id in answered]
    out.counts["decided"] = len(products)

    verdicts = {v.record_id: v for v in consensus.decide(sources, CATEGORY, [p.id for p in products])}
    for p in products:
        changes: dict[str, str] = {}
        if p.writable.get(CATEGORY, False):
            _category(p, verdicts[p.id], preferred, tree, cut_nodes, category_format, changes, out)
        if p.writable.get(TYPE, False):
            value = _clean_answer(preferred.get(p.id, TYPE))
            if isinstance(value, str):
                changes[COLUMNS[TYPE]] = " ".join(value.split())
                out.counts["type_filled"] += 1
            else:
                out.counts["type_empty"] += 1
        if p.writable.get(TAGS, False):
            value = _clean_answer(preferred.get(p.id, TAGS))
            items = value if isinstance(value, tuple) else ()
            cell = tags_cell(items, max_tags)
            out.counts["tags_dropped"] += sum(1 for i in items if not clean_tag(i))
            if cell:
                changes[COLUMNS[TAGS]] = cell
                out.counts["tags_filled"] += 1
            else:
                out.counts["tags_empty"] += 1
        if changes:
            out.updates[p.id] = changes
    return out


def _category(
    p: Product,
    verdict: Verdict,
    preferred: Answers,
    tree: trees.Tree,
    cut_nodes: Collection[str],
    fmt: Literal["path", "id"],
    changes: dict[str, str],
    out: Decisions,
) -> None:
    if verdict.state is VerdictState.AGREE:
        found = where(tree, verdict.chosen, cut_nodes)
        if found.status == "in_cut" and found.node is not None:
            changes[COLUMNS[CATEGORY]] = category_cell(found.node, fmt)
            out.counts["category_accepted"] += 1
            return
        reason = OUTSIDE_CUT
    else:
        reason = verdict.state.value

    hints = []
    for source, value in verdict.by_source.items():
        if where(tree, value, cut_nodes).status == "in_tree":
            hints.append(f"{source}: {HINT_OUTSIDE}")
    mine = preferred.get(p.id, CATEGORY)
    found = where(tree, mine.value if mine else None, cut_nodes)
    prefilled = found.node.path if found.node is not None else ""
    out.review.append(ReviewItem(p.id, COLUMNS[CATEGORY], dict(verdict.by_source), prefilled, reason, "; ".join(hints)))
    out.counts["category_review"] += 1
    out.reasons[reason] += 1


def _clean_answer(a: Answer | None) -> AnswerValue:
    """The value of an answer that passed every check, else None."""
    if a is None or a.flags:
        return None
    if isinstance(a.value, str) and not a.value.strip():
        return None
    return a.value or None

