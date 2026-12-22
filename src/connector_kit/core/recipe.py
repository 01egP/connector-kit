"""What a recipe is, in terms the engine understands. Concrete recipes live in `scenarios`."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from connector_kit.core.report import RunReport, StepResult
from connector_kit.core.spec import ConnectorSpec
from connector_kit.core.types import RunMode


@dataclass(frozen=True)
class StepContext:
    spec: ConnectorSpec
    mode: RunMode
    sample_n: int | None
    work_dir: Path
    step_dir: Path
    previous: Mapping[str, StepResult]

    def step_path(self, step: str) -> Path:
        """Folder of an earlier step, to read its files."""
        return self.work_dir / step


@dataclass(frozen=True)
class Step:
    """One step of a recipe. It writes its files into `ctx.step_dir` and returns what it did.

    `version` is part of the cache key: bump it when the step's logic changes its output.
    `always` runs the step even when its key is unchanged: for a step whose files live outside the work dir
    (the output a person may have moved or deleted). It still gets a key, so the steps after it can be skipped.
    """

    name: str
    run: Callable[[StepContext], StepResult]
    version: str = "1"
    always: bool = False


@dataclass(frozen=True)
class Recipe:
    """A scenario in code. The spec class holds its parameters; `steps` builds the steps for a spec.

    `planned_for` marks a recipe whose spec is accepted but whose steps are not filled yet.
    `needs` lists the registered parts a spec uses, as (registry, name), e.g. ("embedders", "ollama");
    `check` returns problems the spec model cannot see on its own (missing files, mismatched versions).
    """

    name: str
    spec_class: type[ConnectorSpec]
    steps: Callable[[ConnectorSpec], Sequence[Step]]
    description: str = ""
    planned_for: str | None = None
    needs: Callable[[ConnectorSpec], Sequence[tuple[str, str]]] | None = None
    check: Callable[[ConnectorSpec], Sequence[str]] | None = None
    apply: Callable[[ConnectorSpec, Path], StepResult] | None = None
    render_report: Callable[[RunReport, ConnectorSpec], str] | None = None
    versions: Callable[[ConnectorSpec], Mapping[str, str]] | None = None
