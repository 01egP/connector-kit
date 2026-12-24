from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from connector_kit.core import ConfigError, NotYetAvailable
from connector_kit.kit import Kit, spec_hash
from connector_kit.scenarios.shopify_enrich.spec import ShopifyEnrichSpec
from tests.conftest import write_spec


def _data(spec: Path) -> dict:
    return yaml.safe_load(spec.read_text())


def test_example_spec_compiles_with_paths_resolved(shopify_spec: Path) -> None:
    kit = Kit.from_file(shopify_spec)
    spec = kit.spec
    assert isinstance(spec, ShopifyEnrichSpec)
    base = shopify_spec.parent.resolve()
    assert spec.input == base / "products_export.csv"
    assert spec.taxonomy.file == base / "categories.en.json.gz"
    assert spec.work_dir == base / ".connector-kit"
    assert spec.output_dir == base / "out"
    assert spec.prefer == "gpt-6-sol"
    assert [m.name for m in spec.models] == ["gpt-6-luna", "gpt-6-sol"]


def test_spec_is_frozen(shopify_spec: Path) -> None:
    spec = Kit.from_file(shopify_spec).spec
    with pytest.raises(ValidationError):
        spec.overwrite = True  # type: ignore[misc]


@pytest.mark.parametrize(
    ("patch", "expected"),
    [
        ({"colour": "red"}, "colour: unknown key"),
        ({"cut": {"levle": 2}}, "cut.levle: unknown key"),
        ({"models": [{"name": "a", "temperature": 0}, {"name": "b"}]}, "models.0.temperature: unknown key"),
    ],
)
def test_unknown_key_is_named(shopify_spec: Path, patch: dict, expected: str) -> None:
    write_spec(shopify_spec, {**_data(shopify_spec), **patch})
    with pytest.raises(ConfigError, match=expected.replace(".", r"\.")):
        Kit.from_file(shopify_spec)


def test_missing_key_is_named(shopify_spec: Path) -> None:
    data = _data(shopify_spec)
    del data["taxonomy"]
    write_spec(shopify_spec, data)
    with pytest.raises(ConfigError, match="taxonomy: required"):
        Kit.from_file(shopify_spec)


def test_prefer_must_be_one_of_the_models(shopify_spec: Path) -> None:
    write_spec(shopify_spec, {**_data(shopify_spec), "prefer": "gpt-6-terra"})
    with pytest.raises(ConfigError, match="prefer: 'gpt-6-terra' is not one of models"):
        Kit.from_file(shopify_spec)


def test_models_need_two_distinct(shopify_spec: Path) -> None:
    write_spec(shopify_spec, {**_data(shopify_spec), "models": [{"name": "a"}], "prefer": "a"})
    with pytest.raises(ConfigError, match="models"):
        Kit.from_file(shopify_spec)
    write_spec(shopify_spec, {**_data(shopify_spec), "models": [{"name": "a"}, {"name": "a"}], "prefer": "a"})
    with pytest.raises(ConfigError, match="repeated: a"):
        Kit.from_file(shopify_spec)


def test_unknown_and_planned_scenarios(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown scenario 'nope'"):
        Kit.from_dict({"scenario": "nope", "input": "x"}, base_dir=tmp_path)
    with pytest.raises(NotYetAvailable, match="scenario 'supplier_to_shopify' is planned for"):
        Kit.from_dict({"scenario": "supplier_to_shopify", "input": "x"}, base_dir=tmp_path)
    with pytest.raises(ConfigError, match="scenario: required"):
        Kit.from_dict({"input": "x"}, base_dir=tmp_path)


def test_bad_files(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="spec file not found"):
        Kit.from_file(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("scenario: [unclosed\n")
    with pytest.raises(ConfigError, match="not valid YAML"):
        Kit.from_file(bad)
    bad.write_text("- a\n- b\n")
    with pytest.raises(ConfigError, match="must be a mapping"):
        Kit.from_file(bad)


def test_overrides_merge_nested(shopify_spec: Path) -> None:
    spec = Kit.from_file(shopify_spec, {"cut": {"min_votes": 3}, "overwrite": True}).spec
    assert isinstance(spec, ShopifyEnrichSpec)
    assert spec.cut.min_votes == 3 and spec.cut.level == 2 and spec.overwrite


def test_spec_hash_follows_parameters_and_file_content(shopify_spec: Path) -> None:
    first = spec_hash(Kit.from_file(shopify_spec).spec)
    assert spec_hash(Kit.from_file(shopify_spec).spec) == first
    assert spec_hash(Kit.from_file(shopify_spec, {"output_dir": "elsewhere"}).spec) == first
    assert spec_hash(Kit.from_file(shopify_spec, {"cut": {"min_votes": 3}}).spec) != first
    (shopify_spec.parent / "labeling_rules.md").write_text("Prefer the broadest category.\n")
    assert spec_hash(Kit.from_file(shopify_spec).spec) != first


def test_check_reports_missing_files(shopify_spec: Path) -> None:
    (shopify_spec.parent / "categories.en.json.gz").unlink()
    with pytest.raises(ConfigError, match=r"taxonomy\.file: file not found"):
        Kit.from_file(shopify_spec).check()


def test_check_reports_unknown_embedder(shopify_spec: Path) -> None:
    with pytest.raises(ConfigError, match="unknown embedder 'olama'"):
        Kit.from_file(shopify_spec, {"embedder": {"provider": "olama"}}).check()


def test_check_notes_what_is_not_ready(shopify_spec: Path) -> None:
    notes = Kit.from_file(shopify_spec).check()
    assert not any("not runnable yet" in n for n in notes)
    assert not any("enricher 'pileorder'" in n or "format 'csv'" in n for n in notes)
    assert not any("embedder 'ollama'" in n for n in notes)
