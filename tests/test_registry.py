from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from connector_kit.core import ConfigError, LastRun, NotYetAvailable, Registry, RunReport, StepResult, StepRun, Usage
from connector_kit.core.registry import ALL
from connector_kit.core.types import Record, Records
from connector_kit.engine.report import render_report
from connector_kit.kit import Kit


def test_planned_raises_with_version_and_ready_replaces_it() -> None:
    reg: Registry[str] = Registry("format")
    reg.register_planned("xml", "0.9", "some day")
    with pytest.raises(NotYetAvailable, match=r"format 'xml' is planned for 0\.9"):
        reg.get("xml")
    reg.register("xml", "reader")
    assert reg.get("xml") == "reader"
    assert [e.ready for e in reg.entries()] == [True]


def test_unknown_lists_known_names() -> None:
    reg: Registry[str] = Registry("format")
    reg.register("csv", "r")
    with pytest.raises(ConfigError, match=r"unknown format 'tsv'\. Known: csv"):
        reg.get("tsv")


def test_planned_cannot_shadow_ready() -> None:
    reg: Registry[str] = Registry("format")
    reg.register("csv", "r")
    with pytest.raises(ValueError):
        reg.register_planned("csv", "0.2")


def test_every_stub_raises_with_its_version() -> None:
    stubs = 0
    for registry in ALL.values():
        for entry in registry.entries():
            if entry.ready:
                continue
            stubs += 1
            assert entry.version
            with pytest.raises(NotYetAvailable, match=f"planned for {entry.version}"):
                registry.get(entry.name)
    assert stubs >= 7


def test_expected_stubs_are_registered() -> None:
    names = {(kind, e.name) for kind, reg in ALL.items() for e in reg.entries()}
    for need in [
        ("scenarios", "supplier_to_shopify"),
        ("capabilities", "rules"),
        ("capabilities", "drift"),
        ("capabilities", "second_pass"),
        ("formats", "json"),
        ("formats", "xlsx"),
        ("enrichers", "llm"),
    ]:
        assert need in names


def test_shopify_recipe_is_runnable_and_names_bad_files(shopify_spec: Path) -> None:
    kit = Kit.from_file(shopify_spec)
    assert kit.recipe.planned_for is None
    with pytest.raises(ConfigError, match=r"taxonomy\.file: .*cannot read the taxonomy"):
        kit.run()
    review = shopify_spec.parent / "review.csv"
    review.write_text("handle\n")
    with pytest.raises(ConfigError, match="no output of a run yet"):
        kit.apply(review)


def test_records_reject_duplicate_ids() -> None:
    with pytest.raises(ValueError, match="duplicate record id 'a'"):
        Records((Record("a", {}), Record("a", {})))
    records = Records((Record("a", {"t": "1"}), Record("b", {})))
    assert records.ids() == ("a", "b") and records.get("b") is not None and len(records) == 2
    assert Usage("m").cost_usd is None


def test_cost_is_exact_through_the_step_cache() -> None:
    priced = Usage("a", 10, 2, Decimal("0.000123456789"), LastRun(4, Decimal("0.00001"), failed=2))
    result = StepResult("models", usage=(priced, Usage("b", 1, 1, None)))
    back = StepResult.from_json(json.loads(json.dumps(result.to_json())))
    assert back.usage == result.usage
    old = result.to_json()
    del old["usage"][0]["last_run"]["failed"]  # a cache written before the field existed
    last = StepResult.from_json(old).usage[0].last_run
    assert last is not None and last.failed == 0
    assert render_report(RunReport("s", "run", (StepRun(back, False, "k"),), {})).count("price unknown") == 2
