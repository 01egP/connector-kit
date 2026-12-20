"""Recipe `shopify_enrich`: a Shopify product import CSV in, the same CSV out with `Product category`,
`Type` and `Tags` filled, plus `review.csv` and `report.md`.

Steps (filled during 0.1): read the CSV; candidates by embeddings and a cut of the taxonomy; one enricher job
per model on the cut; consensus on the category; Type and Tags from the preferred model; write the CSV,
the review sheet and the report. `apply` moves a worked review sheet into the final CSV.

The spec is complete already, so `connector-kit check` validates real configs; the steps are not.
"""

from __future__ import annotations

from collections.abc import Sequence

from connector_kit.core import ConnectorSpec, NotYetAvailable, Recipe, Step
from connector_kit.scenarios.shopify_enrich.spec import ShopifyEnrichSpec

NAME = "shopify_enrich"
VERSION = "0.1"


def _spec(spec: ConnectorSpec) -> ShopifyEnrichSpec:
    assert isinstance(spec, ShopifyEnrichSpec)
    return spec


def needs(spec: ConnectorSpec) -> Sequence[tuple[str, str]]:
    s = _spec(spec)
    return [
        ("formats", "csv"),
        ("capabilities", "trees"),
        ("capabilities", "models"),
        ("capabilities", "consensus"),
        ("embedders", s.embedder.provider),
        ("enrichers", "pileorder"),
    ]


def check(spec: ConnectorSpec) -> list[str]:
    s = _spec(spec)
    problems = []
    if not s.input.is_file():
        problems.append(f"input: file not found: {s.input}")
    if not s.taxonomy.file.is_file():
        problems.append(
            f"taxonomy.file: file not found: {s.taxonomy.file} "
            "(the Shopify product-taxonomy release file, see the README)"
        )
    if s.labeling_rules is not None and not s.labeling_rules.is_file():
        problems.append(f"labeling_rules: file not found: {s.labeling_rules}")
    return problems


def steps(spec: ConnectorSpec) -> Sequence[Step]:
    raise NotYetAvailable(f"scenario '{NAME}' (running)", VERSION)


RECIPE = Recipe(
    name=NAME,
    spec_class=ShopifyEnrichSpec,
    steps=steps,
    description="Shopify import CSV -> Product category, Type, Tags + review sheet",
    planned_for=VERSION,
    needs=needs,
    check=check,
)
