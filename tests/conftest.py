from __future__ import annotations

from collections.abc import Iterator, Sequence
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from connector_kit.core import SCENARIOS, ConnectorSpec, Recipe, Step, StepContext, StepResult, Usage
from connector_kit.wiring import wire

DATA = Path(__file__).parent / "data"

wire()


@pytest.fixture
def shopify_spec(tmp_path: Path) -> Path:
    """The example spec of the shopify_enrich recipe, with the files it points to created."""
    (tmp_path / "products_export.csv").write_text("Handle,Title\nhat,Hat\n")
    (tmp_path / "categories.en.json.gz").write_bytes(b"")
    (tmp_path / "labeling_rules.md").write_text("Prefer the narrowest category.\n")
    spec = tmp_path / "connector.yaml"
    spec.write_text((DATA / "shopify_enrich.yaml").read_text())
    return spec


def write_spec(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


# A toy recipe to exercise the engine without any real capability.


class ToySpec(ConnectorSpec):
    word: str = "x"
    fail_at: str | None = None


CALLS: list[str] = []


def _copy(ctx: StepContext) -> StepResult:
    CALLS.append("copy")
    spec = ctx.spec
    assert isinstance(spec, ToySpec)
    text = spec.input.read_text()
    (ctx.step_dir / "copy.txt").write_text(text)
    if spec.fail_at == "copy":
        raise ValueError("boom")
    return StepResult("copy", counts={"lines": len(text.splitlines())}, files=("copy.txt",))


def _shout(ctx: StepContext) -> StepResult:
    CALLS.append("shout")
    spec = ctx.spec
    assert isinstance(spec, ToySpec)
    text = (ctx.step_path("copy") / "copy.txt").read_text()
    out = spec.output_dir
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.txt").write_text(text.upper() + spec.word)
    return StepResult(
        "shout",
        counts={"chars": len(text)},
        reasons={"loud": 1},
        usage=(Usage("toy-model", 10, 2, Decimal("0.001")),),
        notes=(f"previous: {ctx.previous['copy'].counts['lines']} lines",),
    )


TOY_VERSIONS = {"shout": "1"}


def _toy_steps(spec: ConnectorSpec) -> Sequence[Step]:
    return [Step("copy", _copy), Step("shout", _shout, version=TOY_VERSIONS["shout"])]


TOY = Recipe(name="toy", spec_class=ToySpec, steps=_toy_steps, description="test recipe")


@pytest.fixture
def toy(tmp_path: Path) -> Iterator[Path]:
    """Register the toy recipe and return a spec path for it."""
    SCENARIOS.register("toy", TOY)
    CALLS.clear()
    TOY_VERSIONS["shout"] = "1"
    (tmp_path / "in.txt").write_text("one\ntwo\n")
    spec = write_spec(tmp_path / "toy.yaml", {"scenario": "toy", "input": "in.txt"})
    yield spec
    SCENARIOS.unregister("toy")
