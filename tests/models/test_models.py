"""models: the pileorder fork builds a valid job, runs the CLI in order, reads answers, flags and cost; the fake
fork answers from a script with the same flags."""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from connector_kit.capabilities.models import (
    INVALID,
    MODEL_FLAG,
    NOT_IN_LIST,
    OTHER,
    FakeEnricher,
    PileorderEnricher,
    Say,
    default_command,
    read_meta,
)
from connector_kit.core import ConfigError, FieldRequest, LastRun, Record, Records, RunError, RunMode, Usage, ValueList

STUB = Path(__file__).with_name("stub_pileorder.py")

VALUES = ValueList(("Home > Kitchen > Mugs", "Home > Kitchen > Kettles", "Apparel > Hats"), "cut")
REQUESTS = (
    FieldRequest("category", "enum", VALUES, required=True),
    FieldRequest("type", "string", max_words=4),
    FieldRequest("tags", "list", max_items=5, pattern=r"[A-Za-z0-9 -]+"),
)
RECORDS = Records(
    (
        Record("mug", {"Title": "Stoneware mug", "Vendor": "Acme"}),
        Record("hat", {"Title": "Wool hat", "Vendor": "Acme"}),
        Record("kettle", {"Title": "Steel kettle", "Vendor": "Acme"}),
        Record("lamp", {"Title": "Desk lamp"}),
    )
)


def stub(job: Path, **kwargs) -> PileorderEnricher:
    enricher = PileorderEnricher("gpt-6-luna", command=(sys.executable, str(STUB)), **kwargs)
    enricher.build(job, RECORDS, ["Title", "Vendor"], REQUESTS, "Each row is one product.")
    return enricher


def script(job: Path, results: list[dict], review: str = "id,source,field,value,reason,suggestion\n",
           cost: str | None = "0.0123") -> None:
    (job / "stub_results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in results))
    (job / "stub_review.csv").write_text(review)
    status = {"spent": {"input_tokens": 1200, "output_tokens": 80, "cost_usd": cost, "prices_as_of": "2026-12-01"},
              "last_run": {"id": 2, "done": 3, "failed": 1, "cost_usd": None if cost is None else "0.0041"}}
    (job / "stub_status.json").write_text(json.dumps(status))


def calls(job: Path) -> list[str]:
    return (job / "calls.txt").read_text().splitlines()


def row(rid: str, category, type_=None, tags=None, status: str = "done") -> dict:
    return {"id": rid, "status": status, "category": category, "type": type_, "tags": tags,
            "needs_review": False, "review_reasons": [], "error": None}


def test_build_writes_rows_values_job_and_meta(tmp_path: Path) -> None:
    job = tmp_path / "job"
    stub(job, reasoning_effort="low", chunk_size=4)
    assert (job / "rows.csv").read_text() == (
        "id,Title,Vendor\nmug,Stoneware mug,Acme\nhat,Wool hat,Acme\nkettle,Steel kettle,Acme\nlamp,Desk lamp,\n"
    )
    assert (job / "values_category.txt").read_text().splitlines() == list(VALUES.values)
    doc = yaml.safe_load((job / "job.yaml").read_text())
    assert doc["model"] == {"name": "gpt-6-luna", "reasoning_effort": "low"}
    assert doc["batching"] == {"chunk_size": 4}
    assert doc["input"]["csv"] == {"id_column": "id", "text_columns": ["Title", "Vendor"]}
    assert doc["fields"][0] == {"name": "category", "type": "enum", "required": True,
                                "values_file": "./values_category.txt", "escape_value": "Other"}
    assert doc["fields"][2]["type"] == "list[string]" and doc["fields"][2]["max_items"] == 5
    assert doc["output"] == {"formats": ["jsonl", "review"], "dir": "./out"}
    meta = read_meta(job)
    assert meta.ids == RECORDS.ids()
    assert meta.requests == REQUESTS


@pytest.mark.parametrize(
    ("requests", "message"),
    [
        ((FieldRequest("Category", "string"),), "lowercase"),
        ((FieldRequest("status", "string"),), "lowercase"),
        ((FieldRequest("a", "string"), FieldRequest("a", "string")), "twice"),
        ((FieldRequest("c", "enum"),), "non-empty value list"),
        ((FieldRequest("c", "enum", ValueList(("A", "Other"), "x")),), "escape value"),
        ((FieldRequest("c", "enum", ValueList(("A", "#B"), "x")),), "one line each"),
        ((), "no fields"),
    ],
)
def test_bad_requests_are_refused(tmp_path: Path, requests, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        PileorderEnricher("m").build(tmp_path, RECORDS, ["Title"], requests, "x")


def test_run_calls_scan_run_export_in_the_job_folder(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    enricher.run(job, RunMode.RUN)
    assert calls(job) == ["scan -c job.yaml", "run --retry-failed -c job.yaml", "export -c job.yaml"]
    assert (job / "run.log").read_text() == "run done\n"


def test_sample_and_dry_run_and_force(tmp_path: Path) -> None:
    job = tmp_path / "job"
    stub(job).run(job, RunMode.SAMPLE, sample_n=3)
    stub(job).run(job, RunMode.DRY_RUN)
    stub(job, force=True).run(job, RunMode.RUN)
    stub(job, force=True).run(job, RunMode.DRY_RUN)
    assert calls(job) == [
        "scan -c job.yaml", "run --dry-run --limit 1 -c job.yaml", "sample --n 3 -c job.yaml", "export -c job.yaml",
        "scan -c job.yaml", "run --dry-run --retry-failed -c job.yaml",
        "scan -c job.yaml", "run --retry-failed --force -c job.yaml", "export -c job.yaml",
        "scan -c job.yaml", "run --dry-run --retry-failed --force -c job.yaml",
    ]


def test_a_failing_command_is_a_run_error_with_its_message(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    (job / "stub_fail").write_text("run")
    with pytest.raises(RunError, match=r"pileorder run failed for model 'gpt-6-luna'.*broke on purpose"):
        enricher.run(job, RunMode.RUN)


def test_sample_stops_when_a_full_run_used_another_config(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    (job / "stub_fail").write_text("run 4")
    with pytest.raises(RunError, match=r"sample for model 'gpt-6-luna'.*earlier full run"):
        enricher.run(job, RunMode.SAMPLE, sample_n=3)
    assert not any(c.startswith("sample") for c in calls(job))


class FakeProviderEnricher(PileorderEnricher):
    """The installed pileorder with its own fake provider: real state on disk, no key, no API."""

    def _job(self, *args):  # type: ignore[no-untyped-def]
        doc = super()._job(*args)
        doc["model"]["provider"] = "fake"
        return doc


def test_real_pileorder_sample_after_a_full_run(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = FakeProviderEnricher("gpt-6-luna")
    enricher.build(job, RECORDS, ["Title", "Vendor"], REQUESTS, "first rules")
    enricher.run(job, RunMode.SAMPLE, sample_n=2)
    enricher.build(job, RECORDS, ["Title", "Vendor"], REQUESTS, "second rules")
    enricher.run(job, RunMode.SAMPLE, sample_n=2)  # after a sample alone new rules are fine
    enricher.run(job, RunMode.RUN)
    enricher.run(job, RunMode.SAMPLE, sample_n=2)  # same rules: the answers of the run are still right
    enricher.build(job, RECORDS, ["Title", "Vendor"], REQUESTS, "third rules")
    with pytest.raises(RunError, match="earlier full run"):
        enricher.run(job, RunMode.SAMPLE, sample_n=2)


def test_real_pileorder_does_not_count_a_row_without_text_as_failed(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = FakeProviderEnricher("gpt-6-luna")
    enricher.build(job, Records((*RECORDS, Record("blank", {}))), ["Title", "Vendor"], REQUESTS, "rules")
    enricher.run(job, RunMode.RUN)
    answers, usage = enricher.collect(job)
    assert {a.record_id for a in answers.items} == set(RECORDS.ids())
    assert usage.last_run is not None and (usage.last_run.records, usage.last_run.failed) == (4, 0)


def test_missing_cli_is_a_run_error(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = PileorderEnricher("m", command=(str(tmp_path / "no-such-pileorder"),))
    enricher.build(job, RECORDS, ["Title"], REQUESTS, "x")
    with pytest.raises(RunError, match="pileorder not found"):
        enricher.run(job, RunMode.RUN)


def test_collect_reads_answers_flags_and_cost(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    script(
        job,
        [
            row("hat", "Apparel > Hats", "Hat", ["wool", "winter"]),
            row("kettle", "Kitchen > Kettle", "Kettle", []),
            row("lamp", None, status="failed"),
            row("mug", "Other", "Mug", ["ceramic"]),
            row("ghost", "Apparel > Hats", "Hat", []),
        ],
        "id,source,field,value,reason,suggestion\n"
        "kettle,rows.csv,category,Kitchen > Kettle,not in the list of allowed values,Home > Kitchen > Kettles\n"
        "kettle,rows.csv,type,Kettle,does not match the pattern x,\n"
        "lamp,rows.csv,,,failed: timeout,\n"
        "mug,rows.csv,category,Other,no allowed value fits (escape value),\n",
    )
    enricher.run(job, RunMode.RUN)
    answers, usage = enricher.collect(job)

    assert answers.source == "gpt-6-luna"
    assert [a.record_id for a in answers.items if a.field == "category"] == ["mug", "hat", "kettle"]  # input order
    mug, hat, kettle = (answers.get(r, "category") for r in ("mug", "hat", "kettle"))
    assert mug is not None and mug.value == "Other" and mug.flags == (OTHER,)
    assert hat is not None and hat.value == "Apparel > Hats" and hat.flags == ()
    assert kettle is not None and kettle.flags == (NOT_IN_LIST,)
    assert answers.get("lamp", "category") is None  # failed row: no answer
    assert answers.get("ghost", "category") is None  # not asked for
    kettle_type = answers.get("kettle", "type")
    assert kettle_type is not None and kettle_type.flags == (INVALID,)
    hat_tags = answers.get("hat", "tags")
    assert hat_tags is not None and hat_tags.value == ("wool", "winter")
    kettle_tags = answers.get("kettle", "tags")
    assert kettle_tags is not None and kettle_tags.value == ()
    assert usage == Usage("gpt-6-luna", 1200, 80, Decimal("0.0123"), LastRun(3, Decimal("0.0041"), failed=1))
    assert calls(job)[-1] == "status --json -c job.yaml"


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\x85"])
def test_collect_keeps_unicode_line_separators_inside_a_value(tmp_path: Path, char: str) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    script(job, [])
    results = [row("hat", "Apparel > Hats", f"Wool{char}hat"), row("mug", "Apparel > Hats", "Mug")]
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results)  # as pileorder writes it
    (job / "stub_results.jsonl").write_text(text, encoding="utf-8")
    enricher.run(job, RunMode.RUN)
    answers, _ = enricher.collect(job)
    hat, mug = answers.get("hat", "type"), answers.get("mug", "type")
    assert hat is not None and hat.value == f"Wool{char}hat"
    assert mug is not None and mug.value == "Mug"


def test_unknown_price_stays_none(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    script(job, [row("hat", "Apparel > Hats")], cost=None)
    enricher.run(job, RunMode.RUN)
    assert enricher.collect(job)[1].cost_usd is None


def test_collect_before_any_run_is_empty_and_calls_nothing(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    answers, usage = enricher.collect(job)
    assert answers.items == () and usage == Usage("gpt-6-luna")
    assert not (job / "calls.txt").exists()


def test_odd_status_json_is_a_run_error(tmp_path: Path) -> None:
    job = tmp_path / "job"
    enricher = stub(job)
    script(job, [row("hat", "Apparel > Hats")])
    (job / "stub_status.json").write_text('{"spent": {"input_tokens": "many"}}')
    enricher.run(job, RunMode.RUN)
    with pytest.raises(RunError, match="unexpected answer"):
        enricher.collect(job)


def test_real_pileorder_accepts_the_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The built job.yaml passes the installed pileorder's own config check: scan and a dry run, no key, no API."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    job = tmp_path / "job"
    enricher = PileorderEnricher("gpt-6-luna", reasoning_effort="low")
    enricher.build(job, RECORDS, ["Title", "Vendor"], REQUESTS, "Each row is one product.")
    enricher.run(job, RunMode.DRY_RUN)
    assert "1 requests would be sent" in (job / "dry-run.log").read_text()
    assert enricher.collect(job)[0].items == ()


def test_default_command_is_the_installed_pileorder() -> None:
    assert Path(default_command()[0]).name.startswith("pileorder")


def test_fake_answers_from_its_script_with_the_same_flags(tmp_path: Path) -> None:
    fake = FakeEnricher(
        "sol",
        {
            "mug": {"category": "Home > Kitchen > Mugs", "type": "Mug", "tags": ["ceramic"]},
            "hat": {"category": "other", "type": Say("Hat", (MODEL_FLAG,))},
            "kettle": {"category": "Kitchen > Kettle"},
        },
        usage=Usage("sol", 10, 2, Decimal("0.001")),
    )
    job = tmp_path / "fake"
    fake.build(job, RECORDS, ["Title"], REQUESTS, "x")
    assert fake.collect(job) == (fake.collect(job)[0], Usage("sol"))  # nothing ran yet
    fake.run(job, RunMode.RUN)
    answers, usage = fake.collect(job)
    assert usage.cost_usd == Decimal("0.001")
    assert answers.get("mug", "tags").value == ("ceramic",)  # type: ignore[union-attr]
    assert answers.get("hat", "category").flags == (OTHER,)  # type: ignore[union-attr]
    assert answers.get("hat", "type").flags == (MODEL_FLAG,)  # type: ignore[union-attr]
    assert answers.get("kettle", "category").flags == (NOT_IN_LIST,)  # type: ignore[union-attr]
    assert answers.get("kettle", "type").value is None  # type: ignore[union-attr]
    assert answers.get("lamp", "category") is None


def test_fake_sample_and_dry_run_answer_only_what_ran(tmp_path: Path) -> None:
    fake = FakeEnricher("sol", {rid: {"category": "Apparel > Hats"} for rid in RECORDS.ids()})
    job = tmp_path / "fake"
    fake.build(job, RECORDS, ["Title"], REQUESTS, "x")
    fake.run(job, RunMode.DRY_RUN)
    assert fake.collect(job)[0].items == ()
    fake.run(job, RunMode.SAMPLE, sample_n=2)
    assert {a.record_id for a in fake.collect(job)[0].items} == {"mug", "hat"}


def test_fake_can_fail(tmp_path: Path) -> None:
    fake = FakeEnricher("sol", {}, fail=True)
    fake.build(tmp_path, RECORDS, ["Title"], REQUESTS, "x")
    with pytest.raises(RunError, match="told to fail"):
        fake.run(tmp_path, RunMode.RUN)


def test_fake_counts_failed_rows_and_skips_rows_without_text(tmp_path: Path) -> None:
    fake = FakeEnricher("sol", {"mug": {"category": "Apparel > Hats"}})
    records = Records((Record("blank", {"Title": " "}), *RECORDS))
    fake.build(tmp_path, records, ["Title"], REQUESTS, "x")
    fake.run(tmp_path, RunMode.SAMPLE, sample_n=2)
    assert fake.runs(tmp_path)[-1]["done"] == ["mug", "hat"]
    assert fake.collect(tmp_path)[1].last_run == LastRun(1, None, failed=1)
