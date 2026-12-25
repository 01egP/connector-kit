"""The `pileorder` fork: one pileorder job per model, built as files and run through the pileorder CLI.

The job folder holds `rows.csv` (id + text columns), `values_<field>.txt` for each enum, `job.yaml` and pileorder's
own state, so a rerun resumes and never pays twice for a finished row; failed rows are sent again. A run is `scan`,
then `run` or `sample`, then `export`, which writes `out/results.jsonl` (values with their real types) and
`out/review.csv` (one line per failed check); `status --json` gives the tokens and the cost, in total and for the
last run alone, priced by pileorder itself (None when the model has no price).
"""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from connector_kit.capabilities.models.answers import answer
from connector_kit.capabilities.models.job import (
    INVALID,
    NOT_IN_LIST,
    OTHER,
    escape_of,
    read_meta,
    values_file,
    write_meta,
)
from connector_kit.core import Answers, FieldRequest, LastRun, Records, RunError, RunMode, Usage

ROWS = "rows.csv"
JOB = "job.yaml"
OUT = "out"
RESULTS = "results.jsonl"
REVIEW = "review.csv"
DEFAULT_SAMPLE = 30
CONFIG_CHANGED = 4  # pileorder's exit code: results of a full run were made with another config

# pileorder's check reasons (its review sheet) -> answer flags; any other failed check is `invalid`.
_REASONS = {
    "no allowed value fits (escape value)": OTHER,
    "not in the list of allowed values": NOT_IN_LIST,
}


class PileorderEnricher:
    """Enricher socket over the pileorder CLI. `name` is the model name and the source of its answers."""

    def __init__(
        self,
        model: str,
        *,
        reasoning_effort: str | None = None,
        chunk_size: int = 6,
        price: Mapping[str, float] | None = None,
        force: bool = False,
        command: Sequence[str] | None = None,
    ) -> None:
        self.name = model
        self.reasoning_effort = reasoning_effort
        self.chunk_size = chunk_size
        self.price = dict(price) if price else None
        self.force = force
        self.command = tuple(command) if command else default_command()

    # build

    def build(
        self,
        job_dir: Path,
        records: Records,
        text_fields: Sequence[str],
        requests: Sequence[FieldRequest],
        instructions: str,
    ) -> None:
        if not text_fields:
            raise ValueError("at least one text field is needed")
        if "id" in text_fields:
            raise ValueError("'id' is the row id column of the job; rename that text field")
        write_meta(job_dir, self.name, records.ids(), requests)
        with (job_dir / ROWS).open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(["id", *text_fields])
            for r in records:
                writer.writerow([r.id, *(r.fields.get(f, "") for f in text_fields)])
        doc = self._job(text_fields, requests, instructions)
        (job_dir / JOB).write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120), "utf-8")

    def _job(self, text_fields: Sequence[str], requests: Sequence[FieldRequest], instructions: str) -> dict[str, Any]:
        model: dict[str, Any] = {"name": self.name}
        if self.reasoning_effort:
            model["reasoning_effort"] = self.reasoning_effort
        if self.price:
            model["price"] = self.price
        return {
            "job": self.name,
            "input": {
                "adapter": "csv",
                "path": f"./{ROWS}",
                "csv": {"id_column": "id", "text_columns": list(text_fields)},
            },
            "model": model,
            "batching": {"chunk_size": self.chunk_size},
            "instructions": instructions,
            "fields": [_field(r) for r in requests],
            "output": {"formats": ["jsonl", "review"], "dir": f"./{OUT}"},
        }

    # run

    def run(self, job_dir: Path, mode: RunMode, *, sample_n: int | None = None) -> None:
        force = ["--force"] if self.force else []
        if mode is RunMode.SAMPLE:
            args = ["sample", "--n", str(sample_n or DEFAULT_SAMPLE)]
        elif mode is RunMode.DRY_RUN:
            args = ["run", "--dry-run", "--retry-failed", *force]
        else:
            args = ["run", "--retry-failed", *force]
        self._call(job_dir, ["scan"])  # records new and changed rows; only those go back to the queue
        if mode is RunMode.SAMPLE:
            self._refuse_stale_sample(job_dir)
        out = self._call(job_dir, args)
        (job_dir / f"{mode.value}.log").write_text(out, encoding="utf-8")
        if mode is not RunMode.DRY_RUN:
            self._call(job_dir, ["export"])

    def _refuse_stale_sample(self, job_dir: Path) -> None:
        """A sample never redoes rows of a full run, so after a config change it would return their old answers.

        pileorder checks for that before a full run; a dry run of one row asks it without calling the model.
        """
        args = ["run", "--dry-run", "--limit", "1"]
        done = self._process(job_dir, args)
        if done.returncode == CONFIG_CHANGED:
            raise RunError(
                f"sample for model '{self.name}' would return answers of an earlier full run, made before the rules, "
                "the value list or the model settings changed; do a full run with force, restore the old settings, "
                "or sample in another work dir"
            )
        self._output(job_dir, args, done)

    def _call(self, job_dir: Path, args: Sequence[str]) -> str:
        return self._output(job_dir, args, self._process(job_dir, args))

    def _process(self, job_dir: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        cmd = [*self.command, *args, "-c", JOB]
        try:
            return subprocess.run(cmd, cwd=job_dir, capture_output=True, text=True, check=False)
        except FileNotFoundError:
            raise RunError(
                f"pileorder not found ({self.command[0]}); install connector-kit with its dependencies"
            ) from None

    def _output(self, job_dir: Path, args: Sequence[str], done: subprocess.CompletedProcess[str]) -> str:
        if done.returncode != 0:
            said = (done.stderr.strip() or done.stdout.strip()).splitlines()[-5:]
            raise RunError(
                f"pileorder {args[0]} failed for model '{self.name}' in {job_dir} (exit {done.returncode}): "
                + (" | ".join(said) or "no message")
            )
        return done.stdout

    # collect

    def collect(self, job_dir: Path) -> tuple[Answers, Usage]:
        meta = read_meta(job_dir)
        wanted = set(meta.ids)
        flags = _review_flags(job_dir / OUT / REVIEW)
        items = []
        results = job_dir / OUT / RESULTS
        if results.is_file():
            for line in results.read_text(encoding="utf-8").split("\n"):  # not splitlines(): U+2028 may be in a value
                if not line.strip():
                    continue
                row = json.loads(line)
                rid = str(row.get("id", ""))
                if rid not in wanted or row.get("status") != "done":
                    continue  # a failed row has no answer; the consumer sees it as missing
                for request in meta.requests:
                    items.append(answer(request, rid, row.get(request.name), flags.get((rid, request.name), ())))
        order = {rid: i for i, rid in enumerate(meta.ids)}
        items.sort(key=lambda a: order[a.record_id])
        return Answers(self.name, tuple(items)), self._usage(job_dir, ran=results.is_file())

    def _usage(self, job_dir: Path, *, ran: bool) -> Usage:
        if not ran:
            return Usage(self.name)
        try:
            doc = json.loads(self._call(job_dir, ["status", "--json"]))
            spent = doc["spent"]
            last = doc.get("last_run")
            return Usage(
                self.name,
                int(spent["input_tokens"]),
                int(spent["output_tokens"]),
                _money(spent.get("cost_usd")),
                None if last is None else LastRun(
                    int(last["done"]), _money(last.get("cost_usd")), int(last["failed"])
                ),
            )
        except (ValueError, KeyError, TypeError, InvalidOperation) as e:
            raise RunError(f"pileorder status --json for model '{self.name}' gave an unexpected answer: {e}") from None


def _money(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def default_command() -> tuple[str, ...]:
    """The pileorder installed next to this Python (the pinned dependency), else the one on PATH."""
    here = Path(sys.executable).parent
    for name in ("pileorder", "pileorder.exe"):
        if (here / name).is_file():
            return (str(here / name),)
    found = shutil.which("pileorder")
    return (found or "pileorder",)


def _field(r: FieldRequest) -> dict[str, Any]:
    kind = {"enum": "enum", "string": "string", "list": "list[string]"}[r.kind]
    doc: dict[str, Any] = {"name": r.name, "type": kind, "required": r.required}
    if r.description:
        doc["description"] = r.description
    if r.kind == "enum":
        doc["values_file"] = f"./{values_file(r.name)}"
        doc["escape_value"] = escape_of(r)
    if r.max_words is not None and r.kind != "enum":
        doc["max_words"] = r.max_words
    if r.max_items is not None and r.kind == "list":
        doc["max_items"] = r.max_items
    if r.pattern is not None and r.kind != "enum":
        doc["regex"] = r.pattern
    return doc


def _review_flags(path: Path) -> dict[tuple[str, str], tuple[str, ...]]:
    flags: dict[tuple[str, str], list[str]] = {}
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            field = row.get("field") or ""
            if not field:
                continue  # a failed unit: no answer is read for it
            flag = _REASONS.get((row.get("reason") or "").strip(), INVALID)
            flags.setdefault((row.get("id") or "", field), []).append(flag)
    return {k: tuple(dict.fromkeys(v)) for k, v in flags.items()}
