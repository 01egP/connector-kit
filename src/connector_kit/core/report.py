"""Building blocks of a run report: what each step did, what it cost, which versions ran."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from connector_kit.core.types import LastRun, Usage


@dataclass(frozen=True)
class StepResult:
    """What one step produced. Serializable, so a skipped step can be reported from its cache.

    `complete=False` means a rerun can get more (a model left rows without an answer): the step is not cached.
    """

    step: str
    counts: Mapping[str, int] = field(default_factory=dict)
    reasons: Mapping[str, int] = field(default_factory=dict)
    usage: tuple[Usage, ...] = ()
    notes: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    complete: bool = True

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["usage"] = [_usage_json(u) for u in self.usage]
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> StepResult:
        return cls(
            step=data["step"],
            counts=dict(data.get("counts", {})),
            reasons=dict(data.get("reasons", {})),
            usage=tuple(_usage_from_json(u) for u in data.get("usage", [])),
            notes=tuple(data.get("notes", [])),
            files=tuple(data.get("files", [])),
            complete=bool(data.get("complete", True)),
        )


def _usage_json(u: Usage) -> dict[str, Any]:
    data = asdict(u)
    data["cost_usd"] = _money_json(u.cost_usd)
    if u.last_run is not None:
        data["last_run"]["cost_usd"] = _money_json(u.last_run.cost_usd)
    return data


def _money_json(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _money(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _usage_from_json(data: Mapping[str, Any]) -> Usage:
    last = data.get("last_run")
    return Usage(
        source=data["source"],
        input_tokens=int(data.get("input_tokens", 0)),
        output_tokens=int(data.get("output_tokens", 0)),
        cost_usd=_money(data.get("cost_usd")),
        last_run=None if last is None else LastRun(
            int(last["records"]), _money(last.get("cost_usd")), int(last.get("failed", 0))
        ),
    )


@dataclass(frozen=True)
class StepRun:
    result: StepResult
    skipped: bool
    key: str


@dataclass(frozen=True)
class RunReport:
    scenario: str
    mode: str
    steps: tuple[StepRun, ...]
    versions: Mapping[str, str]
    sample_n: int | None = None
    started_at: str = ""
    finished_at: str = ""
    report_path: str | None = None

    def usage(self) -> tuple[Usage, ...]:
        """Usage summed per source over all steps; `last_run` is the one of the latest step that has it."""
        totals: dict[str, Usage] = {}
        for run in self.steps:
            for u in run.result.usage:
                prev = totals.get(u.source)
                if prev is None:
                    totals[u.source] = u
                    continue
                cost = None if prev.cost_usd is None or u.cost_usd is None else prev.cost_usd + u.cost_usd
                totals[u.source] = Usage(
                    u.source, prev.input_tokens + u.input_tokens, prev.output_tokens + u.output_tokens, cost,
                    u.last_run or prev.last_run,
                )
        return tuple(totals.values())

    def summary(self) -> str:
        ran = sum(1 for s in self.steps if not s.skipped)
        skipped = len(self.steps) - ran
        line = f"{self.scenario} ({self.mode}): {ran} steps ran, {skipped} skipped (unchanged)"
        return line + (f"; report: {self.report_path}" if self.report_path else "")
