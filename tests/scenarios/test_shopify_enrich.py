"""The `shopify_enrich` recipe end to end: toy taxonomy, fake embedder, scripted models. No network, no keys."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from connector_kit.capabilities.models import FakeEnricher, Say
from connector_kit.capabilities.trees import load_shopify
from connector_kit.cli import app
from connector_kit.core import Answer, Answers, ConfigError, LastRun, RunError, Usage
from connector_kit.kit import Kit
from connector_kit.scenarios.shopify_enrich import steps
from connector_kit.scenarios.shopify_enrich.decide import OUTSIDE_CUT, Product, decide
from connector_kit.scenarios.shopify_enrich.texts import (
    clean,
    clean_tag,
    instructions,
    requests,
    tags_cell,
)
from tests.conftest import write_spec
from tests.trees.conftest import release, write_release

FRIDGE = "Home & Garden > Kitchen & Dining > Kitchen Appliances > Refrigerators"
MICRO = "Home & Garden > Kitchen & Dining > Kitchen Appliances > Microwave Ovens"
DISH = "Home & Garden > Kitchen & Dining > Kitchen Appliances > Dishwashers"
HOSE = "Home & Garden > Lawn & Garden > Gardening > Garden Hoses"
TV = "Electronics > Video > Televisions"
PHONE = "Electronics > Communications > Telephony > Mobile Phones"

CSV = (
    "Handle,Title,Body (HTML),Vendor,Product Category,Type,Tags,Variant SKU\r\n"
    'fridge,Refrigerators,"<p>Big <b>cold</b> box</p>",Acme,,,,F-1\r\n'
    "fridge,,,,,,,F-2\r\n"
    "micro,Microwave Ovens,,Acme,,,,M-1\r\n"
    "dish,Dishwashers,,,,,,D-1\r\n"
    "hose,Garden Hoses,,,,,,H-1\r\n"
    "tv,Televisions,,,,,,T-1\r\n"
    f"phone,Mobile Phones,,,{PHONE},,,P-1\r\n"
    "done,Refrigerators,,,X,Y,Z,X-1\r\n"
    "spare,Refrigerators spare,,,,,,S-1\r\n"
)

SCRIPTS = {
    "luna": {
        "fridge": {"category": FRIDGE, "type": "Fridge", "tags": ["luna"]},
        "micro": {"category": MICRO},
        "dish": {"category": "Other"},
        "hose": {"category": "Other"},
        "tv": {"category": "Other"},
        "phone": {"category": PHONE},
    },
    "sol": {
        "fridge": {"category": FRIDGE, "type": "Refrigerator", "tags": ["kitchen", "cold", "Kitchen"]},
        "micro": {"category": DISH, "type": "Microwave", "tags": Say(["Küche"], ("invalid",))},
        "dish": {"category": DISH, "type": "Dishwasher"},
        "hose": {"category": HOSE},
        "tv": {"category": "Other"},
        "phone": {"category": PHONE, "type": "Phone", "tags": ["mobile", "3.5 GHz", "Café"]},
        "spare": {"category": FRIDGE},
    },
}
COST = {"luna": Decimal("0.010"), "sol": Decimal("0.040")}
BUILT: list[FakeEnricher] = []


def fake_enricher(model, spec):  # type: ignore[no-untyped-def]
    e = FakeEnricher(model.name, SCRIPTS[model.name], usage=Usage(model.name, 100, 20, COST[model.name]))
    BUILT.append(e)
    return e


@pytest.fixture
def connector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setattr(steps, "make_enricher", fake_enricher)
    BUILT.clear()
    (tmp_path / "products_export.csv").write_bytes(CSV.encode())
    write_release(tmp_path / "categories.en.json.gz")
    yield write_spec(
        tmp_path / "connector.yaml",
        {
            "scenario": "shopify_enrich",
            "input": "products_export.csv",
            "taxonomy": {"file": "categories.en.json.gz", "version": "2026-08"},
            "embedder": {"provider": "fake"},
            "models": [{"name": "luna"}, {"name": "sol"}],
            "prefer": "sol",
        },
    )


def rows(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))


def products(path: Path) -> dict[str, dict[str, str]]:
    return {r["Handle"]: r for r in rows(path) if r["Title"]}


def test_full_run_writes_csv_review_and_report(connector: Path) -> None:
    report = Kit.from_file(connector).run()
    out = connector.parent / "out"
    assert [s.result.step for s in report.steps] == ["read", "candidates", "models", "decide", "write"]

    got = products(out / "products_export.csv")
    assert got["fridge"]["Product Category"] == FRIDGE
    assert got["fridge"]["Type"] == "Refrigerator"
    assert got["fridge"]["Tags"] == "kitchen, cold"
    for handle in ("micro", "dish", "hose", "tv", "spare"):
        assert got[handle]["Product Category"] == ""
    assert got["micro"]["Type"] == "Microwave" and got["micro"]["Tags"] == ""
    assert got["phone"]["Product Category"] == PHONE and got["phone"]["Type"] == "Phone"
    assert got["phone"]["Tags"] == "mobile, Cafe"  # one unusable tag does not empty the cell
    assert got["done"]["Type"] == "Y"
    text = (out / "products_export.csv").read_bytes().decode()
    assert "fridge,,,,,,,F-2\r\n" in text and "done,Refrigerators,,,X,Y,Z,X-1\r\n" in text

    review = {r["handle"]: r for r in rows(out / "review.csv")}
    assert list(rows(out / "review.csv")[0]) == [
        "handle", "title", "field", "luna", "sol", "prefilled", "reason", "hint", "final"
    ]
    assert {h: r["reason"] for h, r in review.items()} == {
        "micro": "disagree",
        "dish": "other_one",
        "hose": "invalid",
        "tv": "other_all",
        "spare": "invalid",
    }
    assert review["micro"]["luna"] == MICRO and review["micro"]["prefilled"] == DISH
    assert review["hose"]["prefilled"] == HOSE
    assert review["hose"]["hint"] == "sol: valid in the full taxonomy, not in the cut"
    assert review["tv"]["prefilled"] == "" and review["spare"]["luna"] == ""
    assert review["micro"]["title"] == "Microwave Ovens" and review["micro"]["field"] == "Product category"

    md = (out / "report.md").read_text()
    assert "Single tags dropped: 1 (" in md
    assert "- rows read: 9, products: 8" in md
    assert "- skipped, all three cells already filled: 1" in md
    assert "Kitchen Appliances (" in md
    assert "| Product category | 1 | 5 to review |" in md
    assert "| Type | 4 | 3 left empty |" in md
    assert "| disagree | 1 |" in md and "| other_all | 1 |" in md and "| invalid | 2 |" in md
    assert "| total | 200 | 40 | $0.0500 |" in md
    assert "Per 1,000 products, by the last run alone (6 / 7 products answered): $7.3810." in md  # luna left one out
    assert "- pileorder: " in md and "- embedder: fake mxbai-embed-large" in md


def test_models_get_the_cut_and_cleaned_text(connector: Path) -> None:
    Kit.from_file(connector).run()
    job = connector.parent / ".connector-kit" / "jobs" / "sol"
    values = (job / "values_category.txt").read_text().splitlines()
    assert FRIDGE in values and "Home & Garden > Kitchen & Dining" not in values and HOSE not in values
    records = steps.read_json(connector.parent / ".connector-kit" / "read" / steps.RECORDS)
    fridge = next(p for p in records["products"] if p["id"] == "fridge")
    assert fridge["texts"] == {"Title": "Refrigerators", "Vendor": "Acme", "Description": "Big cold box"}
    assert fridge["writable"] == {"category": True, "type": True, "tags": True}
    assert "done" not in [p["id"] for p in records["products"]]


def test_rerun_pays_nothing_and_rewrites_the_output(connector: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(SCRIPTS, "luna", {**SCRIPTS["luna"], "spare": {"category": FRIDGE}})  # every row answered
    Kit.from_file(connector).run()
    out = connector.parent / "out" / "products_export.csv"
    out.unlink()
    report = Kit.from_file(connector).run()
    assert [s.skipped for s in report.steps] == [True, True, True, True, False]
    assert out.is_file()
    assert len(BUILT) == 2  # no enricher built on the rerun
    assert "got no answer" not in (connector.parent / "out" / "report.md").read_text()


def test_rerun_asks_again_for_rows_without_an_answer(connector: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(SCRIPTS, "sol", {})  # every request to sol failed
    out = connector.parent / "out"
    Kit.from_file(connector).run()
    assert products(out / "products_export.csv")["fridge"]["Type"] == ""
    md = (out / "report.md").read_text()
    assert "- luna: 1 products got no answer" in md and "- sol: 7 products got no answer" in md
    assert "`connector-kit run` sends them again" in md

    monkeypatch.undo()
    monkeypatch.setattr(steps, "make_enricher", fake_enricher)
    report = Kit.from_file(connector).run()
    assert [s.skipped for s in report.steps] == [True, True, False, False, False]
    assert products(out / "products_export.csv")["fridge"]["Type"] == "Refrigerator"


def test_sample_is_repeated_only_when_a_model_answered_nothing(
    connector: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def models_skipped(n: int) -> bool:
        return Kit.from_file(connector).sample(n).steps[2].skipped

    models_skipped(7)
    assert "- luna: at least 1 products got no answer" in (connector.parent / "out" / "report.md").read_text()
    assert models_skipped(7)  # a repeated sample would pay for its finished rows again
    monkeypatch.setitem(SCRIPTS, "sol", {})
    models_skipped(3)
    assert not models_skipped(3)


def test_a_product_without_text_is_not_a_failed_one(connector: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(SCRIPTS, "luna", {**SCRIPTS["luna"], "spare": {"category": FRIDGE}})  # every row answered
    source = connector.parent / "products_export.csv"
    source.write_bytes(source.read_bytes() + b"blank,,,,,,,B-1\r\n")
    Kit.from_file(connector).run()
    md = (connector.parent / "out" / "report.md").read_text()
    assert "## No answer" not in md
    assert "Products without text: 1." in md
    report = Kit.from_file(connector).run()
    assert [s.skipped for s in report.steps] == [True, True, True, True, False]


def test_a_failed_sample_is_not_hidden_by_answers_of_an_earlier_run(
    connector: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down(FakeEnricher):
        def _usage(self, job_dir: Path) -> Usage:
            return Usage(self.name, last_run=LastRun(0, None, failed=3))

    Kit.from_file(connector).run()
    monkeypatch.setattr(steps, "make_enricher", lambda model, spec: Down(model.name, SCRIPTS[model.name]))
    Kit.from_file(connector).sample(3)
    assert "- sol: at least 3 products got no answer" in (connector.parent / "out" / "report.md").read_text()
    assert not Kit.from_file(connector).sample(3).steps[2].skipped


def test_every_copy_of_a_failed_product_is_counted(connector: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """pileorder sends one of several rows with the same text, and counts only that one as failed."""

    class OneSent(FakeEnricher):
        def _usage(self, job_dir: Path) -> Usage:
            return Usage(self.name, last_run=LastRun(0, None, failed=1))

    (connector.parent / "products_export.csv").write_text(
        "Handle,Title\n" + "".join(f"copy-{i},Refrigerators\n" for i in range(5)) + "blank,\n"
    )
    monkeypatch.setattr(steps, "make_enricher", lambda model, spec: OneSent(model.name, {}))
    md = connector.parent / "out" / "report.md"
    Kit.from_file(connector).run()
    assert "- sol: 5 products got no answer" in md.read_text()  # the one without text is counted apart
    Kit.from_file(connector).sample(5)
    assert "- sol: at least 1 products got no answer" in md.read_text()


NO_CATEGORY = "Handle,Title,Type,Tags\nfridge,Refrigerators,,\nmicro,Microwave Ovens,,\ndish,Dishwashers,,\n"


@pytest.mark.parametrize("sample", [None, 1])
def test_report_warns_about_blank_cells_of_an_added_column(connector: Path, sample: int | None) -> None:
    (connector.parent / "products_export.csv").write_text(NO_CATEGORY)
    kit = Kit.from_file(connector)
    _ = kit.run() if sample is None else kit.sample(sample)
    md = (connector.parent / "out" / "report.md").read_text()
    assert "## Before you import" in md
    assert "- column 'Product category' was not in the input; it is added, and blank for 2 of 3 products" in md
    assert "Overwrite products with matching handles" in md


def test_no_import_warning_when_the_columns_were_there(connector: Path) -> None:
    Kit.from_file(connector).run()
    assert "## Before you import" not in (connector.parent / "out" / "report.md").read_text()


def test_apply_warns_about_a_column_it_adds(connector: Path) -> None:
    (connector.parent / "products_export.csv").write_text(
        "Handle,Title,Type,Tags\nmicro,Microwave Ovens,,\ndish,Dishwashers,,\n"
    )
    kit = Kit.from_file(connector)
    kit.run()  # both categories go to review, so the run adds no column
    out = connector.parent / "out"
    sheet = (out / "review.csv").read_text().splitlines()
    (out / "worked.csv").write_text("\n".join([*sheet[:2], sheet[2] + "-"]) + "\n")
    result = CliRunner().invoke(app, ["apply", "-c", str(connector), "--review", str(out / "worked.csv")])
    assert result.exit_code == 0, result.output
    assert "blank for 1 of 2 products" in result.output


def test_apply_reads_a_sheet_saved_with_semicolons(connector: Path) -> None:
    kit = Kit.from_file(connector)
    kit.run()
    out = connector.parent / "out"
    sheet = list(csv.reader(io.StringIO((out / "review.csv").read_text())))
    with (out / "worked.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        csv.writer(fh, delimiter=";").writerows(sheet)
    assert kit.apply(out / "worked.csv").counts == {"applied": 4, "left_empty": 1}


@pytest.mark.parametrize(
    ("last_run", "line"),
    [
        (LastRun(5, Decimal("0.010")), "(5 products answered): $4.0000."),
        (LastRun(0, Decimal(0)), None),  # everything was answered before: this run says nothing about the price
        (LastRun(5, None), None),
        (None, None),
    ],
)
def test_price_per_1000_ignores_earlier_runs(
    connector: Path, monkeypatch: pytest.MonkeyPatch, last_run: LastRun | None, line: str | None
) -> None:
    class Paid(FakeEnricher):
        def _usage(self, job_dir: Path) -> Usage:
            return Usage(self.name, 100, 20, Decimal("0.500"), last_run)

    monkeypatch.setattr(steps, "make_enricher", lambda model, spec: Paid(model.name, SCRIPTS[model.name]))
    Kit.from_file(connector).run()
    md = (connector.parent / "out" / "report.md").read_text()
    assert "| total | 200 | 40 | $1.0000 |" in md
    assert (line in md) if line else ("Per 1,000 products" not in md)


def test_sample_decides_only_the_sample(connector: Path) -> None:
    Kit.from_file(connector).sample(2)
    out = connector.parent / "out" / "sample"
    assert {r["handle"] for r in rows(out / "review.csv")} == {"micro"}
    assert products(out / "products_export.csv")["fridge"]["Product Category"] == FRIDGE
    assert not (connector.parent / "out" / "products_export.csv").exists()
    md = (connector.parent / "out" / "report.md").read_text()
    assert "Products decided: 2 (the sample" in md
    assert "Projection for the whole file (7 products to enrich): $0.1750." in md
    assert "On a small file this is usually too high" in md


def test_dry_run_writes_no_output(connector: Path) -> None:
    Kit.from_file(connector).dry_run()
    out = connector.parent / "out"
    assert not (out / "products_export.csv").exists() and not (out / "review.csv").exists()
    md = (out / "report.md").read_text()
    assert "## Dry run" in md and "- luna: prepared, no estimate printed" in md
    assert "## Decisions" not in md


def test_apply_moves_the_worked_sheet(connector: Path) -> None:
    kit = Kit.from_file(connector)
    kit.run()
    out = connector.parent / "out"
    sheet = rows(out / "review.csv")
    finals = {"micro": MICRO, "dish": "", "hose": "-", "tv": "el-1-1", "spare": ""}
    for r in sheet:
        r["final"] = finals[r["handle"]]
    worked = out / "worked.csv"
    with worked.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sheet[0]))
        w.writeheader()
        w.writerows(sheet)

    result = kit.apply(worked)
    assert result.counts == {"applied": 4, "left_empty": 1}
    got = products(out / "final" / "products_export.csv")
    assert got["micro"]["Product Category"] == MICRO
    assert got["dish"]["Product Category"] == DISH
    assert got["tv"]["Product Category"] == TV
    assert got["spare"]["Product Category"] == FRIDGE
    assert got["hose"]["Product Category"] == ""
    assert got["fridge"]["Product Category"] == FRIDGE
    assert products(out / "products_export.csv")["micro"]["Product Category"] == ""


def test_apply_rejects_a_value_outside_the_tree(connector: Path) -> None:
    kit = Kit.from_file(connector)
    kit.run()
    out = connector.parent / "out"
    text = (out / "review.csv").read_text().replace("other_all,,", "other_all,,Kitchen Gadgets", 1)
    (out / "worked.csv").write_text(text)
    with pytest.raises(RunError, match="'Kitchen Gadgets' is not a category of taxonomy 2026-08"):
        kit.apply(out / "worked.csv")
    assert not (out / "final").exists()


def test_category_as_id(connector: Path) -> None:
    Kit.from_file(connector, {"category_format": "id"}).run()
    assert products(connector.parent / "out" / "products_export.csv")["fridge"]["Product Category"] == "hg-1-1-1"


def test_overwrite_asks_for_every_product(connector: Path) -> None:
    Kit.from_file(connector, {"overwrite": True}).run()
    md = (connector.parent / "out" / "report.md").read_text()
    assert "- skipped, all three cells already filled: 0 (overwrite is on)" in md
    got = products(connector.parent / "out" / "products_export.csv")
    assert got["phone"]["Product Category"] == PHONE  # both models agreed; a skipped product would keep it anyway


def test_taxonomy_version_must_match(connector: Path) -> None:
    write_release(connector.parent / "categories.en.json.gz", release("2025-01"))
    with pytest.raises(ConfigError, match=r"the spec says '2026-08', .* is '2025-01'"):
        Kit.from_file(connector).run()


def test_an_empty_cut_is_a_config_error(connector: Path) -> None:
    with pytest.raises(ConfigError, match=r"lower cut\.min_votes"):
        Kit.from_file(connector, {"cut": {"min_votes": 50}}).run()


def test_output_must_not_overwrite_the_input(connector: Path) -> None:
    with pytest.raises(ConfigError, match="would overwrite the input"):
        Kit.from_file(connector, {"output_dir": "."}).check()


def test_cli_run_and_apply(connector: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["run", "-c", str(connector)])
    assert result.exit_code == 0, result.output
    assert "shopify_enrich (run): 5 steps ran" in result.output
    review = connector.parent / "out" / "review.csv"
    result = runner.invoke(app, ["apply", "-c", str(connector), "--review", str(review)])
    assert result.exit_code == 0, result.output
    assert "applied: 4, left_empty: 1" in result.output


# -- pure parts


def test_decide_guards_an_agreed_value_outside_the_cut(taxonomy_file: Path) -> None:
    tree = load_shopify(taxonomy_file)
    p = Product("x", "X", {"category": True, "type": False, "tags": False})
    sources = [Answers(m, (Answer("x", "category", HOSE),)) for m in ("a", "b")]
    d = decide([p], sources, prefer="b", tree=tree, cut_nodes={"hg-1-1"}, category_format="path", max_tags=5)
    assert d.reasons == {OUTSIDE_CUT: 1} and d.review[0].prefilled == HOSE and not d.updates


@pytest.fixture
def taxonomy_file(tmp_path: Path) -> Path:
    return write_release(tmp_path / "categories.en.json.gz")


def test_texts() -> None:
    assert clean("<p>One&amp;two</p><p>three   four</p>", 3) == "One&two three four"
    assert clean("a<br>b") == "a b"
    assert tags_cell(["a, b", "A b", " ", "c"], 5) == "a b, c"
    assert instructions(None).startswith("Each unit is one product")
    assert instructions("Shoes are Footwear.").endswith("Shoes are Footwear.")


@pytest.mark.parametrize(
    ("raw", "tag"),
    [
        ("4K Ultra HD", "4K Ultra HD"),
        ("built-in", "built-in"),
        ("black & white", "black white"),
        ("4K/UHD", "4K UHD"),
        ("men's", "mens"),
        ("K\u00fcche", "Kuche"),
        ("Ku\u0308che", "Kuche"),
        ("\u0447\u0430\u0439\u043d\u0438\u043a", "\u0447\u0430\u0439\u043d\u0438\u043a"),
        ("3.5 GHz", ""),
        ("13,75 cm", ""),
        ("1/2 inch", ""),
        ("C++", ""),
        ("50%", ""),
        (" - ", ""),
        ("x" * 256, ""),
    ],
)
def test_clean_tag(raw: str, tag: str) -> None:
    assert clean_tag(raw) == tag


def test_one_bad_tag_does_not_take_the_list_with_it() -> None:
    assert tags_cell(["AMD", "2.8 GHz", "16 MB cache"], 2) == "AMD, 16 MB cache"


def test_models_get_no_tag_pattern() -> None:
    from connector_kit.core import ValueList

    tags = next(r for r in requests(ValueList("categories", ("A",)), 5) if r.name == "tags")
    assert tags.pattern is None
