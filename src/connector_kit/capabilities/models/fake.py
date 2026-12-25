"""The `fake` fork: scripted answers for tests, no model, no subprocess, the same job folder contract.

A script maps record id -> field -> value. A value is a string, a list (for list fields), None, or `Say` to add
flags such as `model_flag`. A record missing from the script gets no answer, like a row a model failed on;
a record with no text is not asked about at all, as in pileorder.
Flags from the field's rules (`other`, `not_in_list`, `invalid`) are added exactly as for the pileorder fork.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from connector_kit.capabilities.models.answers import answer
from connector_kit.capabilities.models.job import read_meta, write_meta
from connector_kit.core import Answers, FieldRequest, LastRun, Records, RunError, RunMode, Usage

RUNS = "runs.json"
BLANK = "blank.json"


@dataclass(frozen=True)
class Say:
    """A scripted answer with flags of its own."""

    value: object
    flags: tuple[str, ...] = ()


class FakeEnricher:
    def __init__(
        self,
        name: str,
        script: Mapping[str, Mapping[str, object]],
        *,
        usage: Usage | None = None,
        fail: bool = False,
    ) -> None:
        self.name = name
        self.script = script
        self.usage = usage or Usage(name)
        self.fail = fail

    def build(
        self,
        job_dir: Path,
        records: Records,
        text_fields: Sequence[str],
        requests: Sequence[FieldRequest],
        instructions: str,
    ) -> None:
        write_meta(job_dir, self.name, records.ids(), requests)
        blank = [r.id for r in records if not any(r.fields.get(f, "").strip() for f in text_fields)]
        (job_dir / BLANK).write_text(json.dumps(blank))
        (job_dir / "instructions.txt").write_text(instructions, encoding="utf-8")

    def run(self, job_dir: Path, mode: RunMode, *, sample_n: int | None = None) -> None:
        if self.fail:
            raise RunError(f"fake enricher '{self.name}' was told to fail")
        blank = set(json.loads((job_dir / BLANK).read_text()))
        ids = [rid for rid in read_meta(job_dir).ids if rid not in blank]
        done = [] if mode is RunMode.DRY_RUN else list(ids[:sample_n] if mode is RunMode.SAMPLE and sample_n else ids)
        runs_path = job_dir / RUNS
        runs = json.loads(runs_path.read_text()) if runs_path.is_file() else []
        runs.append({"mode": mode.value, "done": done})
        runs_path.write_text(json.dumps(runs, indent=2))

    def runs(self, job_dir: Path) -> list[dict[str, object]]:
        path = job_dir / RUNS
        return json.loads(path.read_text()) if path.is_file() else []

    def collect(self, job_dir: Path) -> tuple[Answers, Usage]:
        meta = read_meta(job_dir)
        done = {rid for r in self.runs(job_dir) for rid in r["done"]}  # type: ignore[union-attr]
        items = []
        for rid in meta.ids:
            if rid not in done or rid not in self.script:
                continue
            said = self.script[rid]
            for request in meta.requests:
                raw = said.get(request.name)
                flags: tuple[str, ...] = ()
                if isinstance(raw, Say):
                    raw, flags = raw.value, raw.flags
                items.append(answer(request, rid, raw, flags))
        return Answers(self.name, tuple(items)), (self._usage(job_dir) if done else Usage(self.name))

    def _usage(self, job_dir: Path) -> Usage:
        """The scripted usage; unless it says otherwise, all of it was spent by the last run."""
        if self.usage.last_run is not None:
            return self.usage
        last: list[str] = self.runs(job_dir)[-1]["done"]  # type: ignore[assignment]
        answered = sum(1 for rid in last if rid in self.script)
        return replace(self.usage, last_run=LastRun(answered, self.usage.cost_usd, len(last) - answered))
