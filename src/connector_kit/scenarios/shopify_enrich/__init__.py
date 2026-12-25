"""Recipe `shopify_enrich`: a Shopify product import CSV in, the same CSV out with `Product category`,
`Type` and `Tags` filled, plus `review.csv` and `report.md`.

Steps: read the CSV; candidates by embeddings and a cut of the taxonomy; one enricher job per model on the cut;
consensus on the category, Type and Tags from the preferred model; write the CSV and the review sheet. The
report is rendered from what the steps counted. `apply` moves a worked review sheet into the final CSV.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from importlib import metadata

from connector_kit.core import ConnectorSpec, Recipe, Step
from connector_kit.scenarios.shopify_enrich import steps as _steps
from connector_kit.scenarios.shopify_enrich.apply import apply
from connector_kit.scenarios.shopify_enrich.report import render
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
    for out in (s.output_dir, s.output_dir / _steps.SAMPLE_DIR, s.output_dir / _steps.FINAL_DIR):
        if (out / s.input.name).resolve() == s.input.resolve():
            problems.append(f"output_dir: the output would overwrite the input {s.input}; choose another folder")
    return problems


def recipe_steps(spec: ConnectorSpec) -> Sequence[Step]:
    return [
        Step("read", _steps.read_step, version="2"),
        Step("candidates", _steps.candidates_step),
        Step("models", _steps.models_step, version="5"),
        Step("decide", _steps.decide_step, version="2"),
        Step("write", _steps.write_step, always=True),
    ]


def versions(spec: ConnectorSpec) -> Mapping[str, str]:
    s = _spec(spec)
    try:
        pileorder = metadata.version("pileorder")
    except metadata.PackageNotFoundError:
        pileorder = "not installed"
    return {
        "pileorder": pileorder,
        "taxonomy": f"Shopify product taxonomy {s.taxonomy.version}",
        "models": ", ".join(m.name + (f" ({m.reasoning_effort})" if m.reasoning_effort else "") for m in s.models),
        "prefer": s.prefer,
        "embedder": f"{s.embedder.provider} {s.embedder.model}",
    }


def _render(report, spec):  # type: ignore[no-untyped-def]
    return render(report, _spec(spec))


RECIPE = Recipe(
    name=NAME,
    spec_class=ShopifyEnrichSpec,
    steps=recipe_steps,
    description="Shopify import CSV -> Product category, Type, Tags + review sheet",
    needs=needs,
    check=check,
    apply=apply,
    render_report=_render,
    versions=versions,
)
