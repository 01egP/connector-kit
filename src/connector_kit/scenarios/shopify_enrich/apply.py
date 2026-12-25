"""`apply`: move a worked review sheet into the final CSV.

The base is the CSV the last run wrote (accepted categories, Type, Tags); the sheet adds the categories a person
decided. For each row the value is `final`, or `prefilled` when `final` is empty; `-` leaves the cell empty. Every
value is checked against the full taxonomy: if any is unknown, nothing is written and the rows are listed.
The result goes to `<output_dir>/final/<input name>`; the run's own CSV stays as it was.
"""

from __future__ import annotations

from pathlib import Path

from connector_kit.capabilities import formats
from connector_kit.core import ConfigError, ConnectorSpec, RunError, StepResult
from connector_kit.scenarios.shopify_enrich.decide import category_cell
from connector_kit.scenarios.shopify_enrich.spec import ShopifyEnrichSpec
from connector_kit.scenarios.shopify_enrich.steps import FINAL_DIR, blank_warnings, load_tree
from connector_kit.scenarios.shopify_enrich.texts import CATEGORY, COLUMNS

SKIP = "-"
REQUIRED = ("handle", "field", "prefilled", "final")


def apply(spec: ConnectorSpec, review: Path) -> StepResult:
    assert isinstance(spec, ShopifyEnrichSpec)
    base = spec.output_dir / spec.input.name
    if not base.is_file():
        raise ConfigError(f"{base}: no output of a run yet; run `connector-kit run` first, then apply the review")
    rows = formats.read_sheet(review)
    if rows:
        absent = [c for c in REQUIRED if c not in rows[0]]
        if absent:
            raise ConfigError(f"{review}: not a review sheet of this connector, missing columns: {', '.join(absent)}")

    tree = load_tree(spec)
    reader = formats.ShopifyCsv()
    table = reader.read(base)
    updates: dict[str, dict[str, str]] = {}
    rejected: list[str] = []
    left_empty = 0
    for n, row in enumerate(rows, start=2):
        handle, field = row["handle"].strip(), row["field"].strip()
        if field != COLUMNS[CATEGORY]:
            rejected.append(f"line {n}: field '{field}' is not reviewed by this connector")
            continue
        if table.records.get(handle) is None:
            rejected.append(f"line {n}: no product '{handle}' in {base.name}")
            continue
        value = row["final"].strip() or row["prefilled"].strip()
        if not value or value == SKIP:
            left_empty += 1
            continue
        node = tree.find(value)
        if node is None:
            rejected.append(f"line {n} ({handle}): '{value}' is not a category of taxonomy {tree.version}")
            continue
        updates.setdefault(handle, {})[COLUMNS[CATEGORY]] = category_cell(node, spec.category_format)

    if rejected:
        shown = "\n".join(f"  {r}" for r in rejected[:20])
        more = f"\n  ... and {len(rejected) - 20} more" if len(rejected) > 20 else ""
        raise RunError(f"{review}: {len(rejected)} rows rejected, nothing written; fix them and apply again\n"
                       f"{shown}{more}")

    out = spec.output_dir / FINAL_DIR / spec.input.name
    reader.write(table, updates, out)
    return StepResult("apply", counts={"applied": len(updates), "left_empty": left_empty},
                      notes=blank_warnings(table, updates), files=(str(out),))
