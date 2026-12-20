"""Sockets: the small interfaces that outer forks plug into. The embedder socket lives in `trees`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol

from connector_kit.core.types import Answers, FieldRequest, Records, RunMode, Table, Usage


class Reader(Protocol):
    def read(self, path: Path) -> Table:
        """Read a file into a `Table` that can be written back unchanged."""
        ...


class Writer(Protocol):
    def write(self, table: Table, updates: Mapping[str, Mapping[str, str]], path: Path) -> None:
        """Write `table` to `path`, changing only `updates` (record id -> field -> new value)."""
        ...


class Enricher(Protocol):
    """Fills fields of records with a model. Works through files in `job_dir` so runs can resume."""

    name: str

    def build(
        self,
        job_dir: Path,
        records: Records,
        text_fields: Sequence[str],
        requests: Sequence[FieldRequest],
        instructions: str,
    ) -> None:
        """Prepare the job: inputs, value lists, instructions."""
        ...

    def run(self, job_dir: Path, mode: RunMode, *, sample_n: int | None = None) -> None:
        """Run the prepared job (fully, on a sample, or as a dry run that only estimates)."""
        ...

    def collect(self, job_dir: Path) -> tuple[Answers, Usage]:
        """Read the answers and what they cost."""
        ...
