"""`Kit`: the facade. Compiles a YAML spec into a frozen spec object, wires the parts, runs the recipe.

The CLI and `run_connector()` are thin wrappers around it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from connector_kit import __version__
from connector_kit.core import (
    LATER,
    SCENARIOS,
    ConfigError,
    ConnectorSpec,
    NotYetAvailable,
    Recipe,
    RunMode,
    RunReport,
    StepResult,
)
from connector_kit.core.registry import ALL
from connector_kit.engine import run_recipe
from connector_kit.wiring import wire


def _deep_merge(base: dict[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in extra.items():
        if isinstance(v, Mapping) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _format_errors(e: ValidationError, source: str) -> str:
    lines = []
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"])
        if err["type"] == "extra_forbidden":
            msg = "unknown key (check the spelling, or remove it)"
        elif err["type"] == "missing":
            msg = "required"
        else:
            msg = str(err["msg"]).removeprefix("Value error, ")
        lines.append(f"  {loc}: {msg}" if loc else f"  {msg}")
    return f"{source}: invalid spec\n" + "\n".join(lines)


def _paths(value: object) -> Iterator[Path]:
    if isinstance(value, Path):
        yield value
    elif isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from _paths(getattr(value, name))
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _paths(item)


def spec_hash(spec: ConnectorSpec) -> str:
    """Hash of the spec and of the content of every file it points to; output and work dirs excluded."""
    h = hashlib.sha256()
    data = spec.model_dump(mode="json", exclude=set(spec.cache_exempt))
    h.update(json.dumps(data, sort_keys=True).encode())
    for name in type(spec).model_fields:
        if name in spec.cache_exempt:
            continue
        for path in _paths(getattr(spec, name)):
            if path.is_file():
                h.update(b"\0" + str(path).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def compile_spec(data: Mapping[str, Any], *, base_dir: Path, source: str = "spec") -> tuple[Recipe, ConnectorSpec]:
    wire()
    scenario = data.get("scenario")
    if not isinstance(scenario, str) or not scenario:
        known = ", ".join(sorted(SCENARIOS.names()))
        raise ConfigError(f"{source}: scenario: required, one of: {known}")
    recipe = SCENARIOS.get(scenario)
    assert isinstance(recipe, Recipe)
    try:
        spec = recipe.spec_class.model_validate(dict(data), context={"base_dir": base_dir})
    except ValidationError as e:
        raise ConfigError(_format_errors(e, source)) from None
    return recipe, spec


class Kit:
    def __init__(self, recipe: Recipe, spec: ConnectorSpec, *, source: str = "spec") -> None:
        self.recipe = recipe
        self.spec = spec
        self.source = source

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, base_dir: Path, source: str = "spec") -> Kit:
        recipe, spec = compile_spec(data, base_dir=base_dir, source=source)
        return cls(recipe, spec, source=source)

    @classmethod
    def from_file(cls, path: Path | str, overrides: Mapping[str, Any] | None = None) -> Kit:
        path = Path(path)
        if not path.is_file():
            raise ConfigError(f"spec file not found: {path} (pass it with -c / --config)")
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise ConfigError(f"{path}: not valid YAML: {e}") from None
        if not isinstance(data, dict):
            raise ConfigError(f"{path}: the spec must be a mapping of keys to values")
        if overrides:
            data = _deep_merge(data, overrides)
        return cls.from_dict(data, base_dir=path.parent.resolve(), source=str(path))

    @property
    def spec_hash(self) -> str:
        return spec_hash(self.spec)

    def versions(self) -> dict[str, str]:
        extra = self.recipe.versions(self.spec) if self.recipe.versions else {}
        return {"connector-kit": __version__, **extra}

    def check(self) -> list[str]:
        """Validate files and parts the spec uses, with no network. Raises on problems, returns notes."""
        problems = list(self.recipe.check(self.spec)) if self.recipe.check else []
        notes = []
        if self.recipe.planned_for:
            notes.append(f"scenario '{self.recipe.name}' is not runnable yet: planned for {self.recipe.planned_for}")
        for registry_name, name in self.recipe.needs(self.spec) if self.recipe.needs else ():
            registry = ALL[registry_name]
            if not registry.knows(name):
                problems.append(f"unknown {registry.kind} '{name}'. Known: {', '.join(sorted(registry.names()))}")
            elif not registry.is_ready(name):
                notes.append(f"{registry.kind} '{name}' is planned for {registry.planned_version(name)}")
        if problems:
            raise ConfigError(f"{self.source}: spec check failed\n" + "\n".join(f"  {p}" for p in problems))
        return notes

    def _run(self, mode: RunMode, sample_n: int | None = None) -> RunReport:
        self.check()
        return run_recipe(
            self.recipe, self.spec, spec_hash=self.spec_hash, mode=mode, sample_n=sample_n, versions=self.versions()
        )

    def run(self) -> RunReport:
        return self._run(RunMode.RUN)

    def sample(self, n: int = 20) -> RunReport:
        if n < 1:
            raise ConfigError("sample size must be at least 1")
        return self._run(RunMode.SAMPLE, n)

    def dry_run(self) -> RunReport:
        return self._run(RunMode.DRY_RUN)

    def apply(self, review_csv: Path | str) -> StepResult:
        if self.recipe.apply is None:
            raise NotYetAvailable(f"apply for scenario '{self.recipe.name}'", self.recipe.planned_for or LATER)
        review = Path(review_csv)
        if not review.is_file():
            raise ConfigError(f"review sheet not found: {review}")
        self.check()
        return self.recipe.apply(self.spec, review)
