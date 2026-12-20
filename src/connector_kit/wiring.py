"""The one place that says what exists: ready parts and planned stubs with their versions.

`wire()` fills the registries in `core`; it is idempotent. When a part gets built, its
`register_planned` line here becomes a `register` line.
"""

from __future__ import annotations

from connector_kit.capabilities import trees
from connector_kit.core import CAPABILITIES, EMBEDDERS, ENRICHERS, FORMATS, LATER, SCENARIOS
from connector_kit.scenarios import shopify_enrich

V01 = "0.1"

_wired = False


def wire() -> None:
    global _wired
    if _wired:
        return

    SCENARIOS.register(shopify_enrich.NAME, shopify_enrich.RECIPE, shopify_enrich.RECIPE.description)
    SCENARIOS.register_planned(
        "supplier_to_shopify", LATER, "supplier price list -> Shopify import CSV with a markup, rules without AI"
    )

    CAPABILITIES.register_planned("formats", V01, "read and write files without changing what was not asked")
    CAPABILITIES.register("trees", trees, "large value trees: candidates by embeddings, a cut, checks")
    CAPABILITIES.register_planned("models", V01, "fill fields with AI through an enricher")
    CAPABILITIES.register_planned("consensus", V01, "compare answers of several models")
    CAPABILITIES.register_planned(
        "second_pass", LATER, "second pass over top candidates when every model answered the escape value"
    )
    CAPABILITIES.register_planned("rules", LATER, "AI proposes mapping rules, a person confirms them")
    CAPABILITIES.register_planned("drift", LATER, "notice when an input format changed")

    FORMATS.register_planned("csv", V01, "Shopify product import CSV, byte-identical round trip")
    FORMATS.register_planned("json", LATER)
    FORMATS.register_planned("xlsx", LATER)

    ENRICHERS.register_planned("pileorder", V01, "pileorder CLI as a subprocess, jobs as files")
    ENRICHERS.register_planned("fake", V01, "scripted answers for tests")
    ENRICHERS.register_planned("llm", LATER, "direct model calls")

    EMBEDDERS.register("ollama", trees.OllamaEmbedder, "local Ollama over HTTP")
    EMBEDDERS.register("fake", trees.FakeEmbedder, "deterministic vectors for tests")

    _wired = True
