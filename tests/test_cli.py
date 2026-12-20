from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from connector_kit import __version__
from connector_kit.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0 and __version__ in result.output


def test_scenarios_lists_state() -> None:
    result = runner.invoke(app, ["scenarios"])
    assert result.exit_code == 0
    out = result.output
    for title in ("scenarios:", "capabilities:", "formats:", "enrichers:", "embedders:"):
        assert title in out
    assert "shopify_enrich" in out and "supplier_to_shopify" in out
    assert "spec ready, run 0.1" in out
    assert "planned for 0.1" in out and "planned for a later version" in out


def test_check_ok_with_notes(shopify_spec: Path) -> None:
    result = runner.invoke(app, ["check", "-c", str(shopify_spec)])
    assert result.exit_code == 0, result.output
    assert "spec is valid" in result.output
    assert "note: scenario 'shopify_enrich' is not runnable yet" in result.output


def test_config_error_exit_code(shopify_spec: Path) -> None:
    shopify_spec.write_text(shopify_spec.read_text() + "colour: red\n")
    result = runner.invoke(app, ["check", "-c", str(shopify_spec)])
    assert result.exit_code == 1
    assert "colour: unknown key" in result.output


def test_not_yet_available_is_a_config_error(shopify_spec: Path) -> None:
    result = runner.invoke(app, ["run", "-c", str(shopify_spec)])
    assert result.exit_code == 1
    assert "planned for 0.1" in result.output


def test_run_and_sample_on_the_toy_recipe(toy: Path) -> None:
    result = runner.invoke(app, ["run", "-c", str(toy)])
    assert result.exit_code == 0, result.output
    assert "toy (run): 2 steps ran, 0 skipped" in result.output
    result = runner.invoke(app, ["sample", "-c", str(toy), "--n", "1"])
    assert result.exit_code == 0 and "toy (sample)" in result.output
    result = runner.invoke(app, ["run", "-c", str(toy), "--dry-run"])
    assert result.exit_code == 0 and "toy (dry-run)" in result.output


def test_run_error_exit_code(toy: Path) -> None:
    toy.write_text(toy.read_text() + "fail_at: copy\n")
    result = runner.invoke(app, ["run", "-c", str(toy)])
    assert result.exit_code == 2
    assert "step 'copy' failed" in result.output
