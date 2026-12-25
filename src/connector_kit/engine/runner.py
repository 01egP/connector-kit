"""Run a recipe: steps in order, each in its own folder of the work dir, skipped when nothing changed.

The work dir is the border on disk: every step writes its files into `work_dir/<step>/`. A step's cache
key chains the spec hash, the run mode, the step's name and version, and the key of the step before it, so
a change upstream reruns everything after it. A step that fails, or says its result is not complete, leaves no key
and runs again next time; the steps after a step that ran always run.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from connector_kit.core import (
    ConnectorKitError,
    ConnectorSpec,
    Recipe,
    RunError,
    RunMode,
    RunReport,
    StepContext,
    StepResult,
    StepRun,
)
from connector_kit.engine.report import render_report

KEY_FILE = ".key"
RESULT_FILE = "result.json"
REPORT_FILE = "report.md"


def step_key(previous_key: str, *parts: str) -> str:
    h = hashlib.sha256(previous_key.encode())
    for part in parts:
        h.update(b"\0" + part.encode())
    return h.hexdigest()


def _cached(step_dir: Path, key: str) -> StepResult | None:
    key_file, result_file = step_dir / KEY_FILE, step_dir / RESULT_FILE
    if not key_file.is_file() or not result_file.is_file():
        return None
    if key_file.read_text().strip() != key:
        return None
    try:
        return StepResult.from_json(json.loads(result_file.read_text()))
    except (ValueError, KeyError, TypeError):
        return None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def run_recipe(
    recipe: Recipe,
    spec: ConnectorSpec,
    *,
    spec_hash: str,
    mode: RunMode = RunMode.RUN,
    sample_n: int | None = None,
    versions: Mapping[str, str] | None = None,
) -> RunReport:
    steps = list(recipe.steps(spec))
    names = [s.name for s in steps]
    if len(set(names)) != len(names):
        raise RunError(f"recipe '{recipe.name}' has repeated step names: {names}")

    started = _now()
    work_dir = spec.work_dir
    work_dir.mkdir(parents=True, exist_ok=True)
    key = step_key(spec_hash, recipe.name, mode.value, str(sample_n))
    runs: list[StepRun] = []
    previous: dict[str, StepResult] = {}
    upstream_ran = False

    for step in steps:
        key = step_key(key, step.name, step.version)
        step_dir = work_dir / step.name
        result = None if step.always or upstream_ran else _cached(step_dir, key)
        skipped = result is not None
        if result is None:
            if step_dir.exists():
                shutil.rmtree(step_dir)
            step_dir.mkdir(parents=True)
            ctx = StepContext(spec, mode, sample_n, work_dir, step_dir, dict(previous))
            try:
                result = step.run(ctx)
            except ConnectorKitError:
                raise
            except Exception as e:  # a bug or an unexpected failure inside a step
                raise RunError(f"step '{step.name}' failed: {type(e).__name__}: {e}") from e
            (step_dir / RESULT_FILE).write_text(json.dumps(result.to_json(), indent=2, ensure_ascii=False))
            if result.complete:
                (step_dir / KEY_FILE).write_text(key)
            upstream_ran = upstream_ran or not step.always
        previous[step.name] = result
        runs.append(StepRun(result, skipped, key))

    report = RunReport(
        scenario=recipe.name,
        mode=mode.value,
        steps=tuple(runs),
        versions=dict(versions or {}),
        sample_n=sample_n,
        started_at=started,
        finished_at=_now(),
    )
    text = recipe.render_report(report, spec) if recipe.render_report else render_report(report)
    spec.output_dir.mkdir(parents=True, exist_ok=True)
    report_path = spec.output_dir / REPORT_FILE
    report_path.write_text(text, encoding="utf-8")
    return RunReport(**{**report.__dict__, "report_path": str(report_path)})
