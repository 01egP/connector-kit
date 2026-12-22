from __future__ import annotations

from pathlib import Path

import pytest

from connector_kit.api import run_connector
from connector_kit.core import RunError
from connector_kit.kit import Kit
from tests.conftest import CALLS, TOY_VERSIONS


def test_runs_steps_and_writes_report(toy: Path) -> None:
    report = Kit.from_file(toy).run()
    out = toy.parent / "out"
    assert (out / "result.txt").read_text() == "ONE\nTWO\nx"
    assert CALLS == ["copy", "shout"]
    assert [s.skipped for s in report.steps] == [False, False]
    text = (out / "report.md").read_text()
    assert "# connector-kit report: toy" in text
    assert "| copy | ran | lines: 2 |" in text
    assert "previous: 2 lines" in text
    assert "| toy-model | 10 | 2 | $0.0010 |" in text
    assert "| loud | 1 |" in text
    assert "- connector-kit: " in text
    assert (toy.parent / ".connector-kit" / "copy" / "copy.txt").is_file()


def test_rerun_skips_unchanged_steps(toy: Path) -> None:
    Kit.from_file(toy).run()
    CALLS.clear()
    report = Kit.from_file(toy).run()
    assert CALLS == []
    assert [s.skipped for s in report.steps] == [True, True]
    assert "skipped (unchanged)" in (toy.parent / "out" / "report.md").read_text()
    assert report.steps[0].result.counts == {"lines": 2}


def test_changed_spec_or_input_reruns_everything(toy: Path) -> None:
    Kit.from_file(toy).run()
    CALLS.clear()
    Kit.from_file(toy, {"word": "y"}).run()
    assert CALLS == ["copy", "shout"]
    CALLS.clear()
    (toy.parent / "in.txt").write_text("three\n")
    Kit.from_file(toy, {"word": "y"}).run()
    assert CALLS == ["copy", "shout"]


def test_new_step_version_reruns_from_that_step(toy: Path) -> None:
    Kit.from_file(toy).run()
    CALLS.clear()
    TOY_VERSIONS["shout"] = "2"
    Kit.from_file(toy).run()
    assert CALLS == ["shout"]


def test_mode_is_part_of_the_key(toy: Path) -> None:
    Kit.from_file(toy).run()
    CALLS.clear()
    report = Kit.from_file(toy).sample(1)
    assert CALLS == ["copy", "shout"]
    assert report.mode == "sample" and report.sample_n == 1


def test_failed_step_leaves_no_key_and_runs_again(toy: Path) -> None:
    with pytest.raises(RunError, match="step 'copy' failed: ValueError: boom"):
        Kit.from_file(toy, {"fail_at": "copy"}).run()
    assert not (toy.parent / ".connector-kit" / "copy" / ".key").exists()
    CALLS.clear()
    with pytest.raises(RunError):
        Kit.from_file(toy, {"fail_at": "copy"}).run()
    assert CALLS == ["copy"]


def test_run_connector_with_overrides(toy: Path) -> None:
    report = run_connector(toy, word="!", output_dir="elsewhere")
    assert (toy.parent / "elsewhere" / "result.txt").read_text().endswith("!")
    assert report.report_path and report.report_path.endswith("report.md")
    assert run_connector(toy, mode="dry-run", word="!").mode == "dry-run"
