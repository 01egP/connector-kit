"""`report.md` of a `shopify_enrich` run: what was read, the cut, the decisions, the cost, the versions."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from connector_kit.core import RunReport, StepResult, Usage
from connector_kit.scenarios.shopify_enrich.decide import REASONS
from connector_kit.scenarios.shopify_enrich.spec import ShopifyEnrichSpec

_REASON_TEXT = {
    "disagree": "the models chose different categories",
    "other_one": "one model found nothing in the list (Other)",
    "other_all": "every model found nothing in the list (Other); a second pass over top candidates is planned "
                 "for a later version",
    "invalid": "an answer is missing, outside the list or failed a check",
    "outside_cut": "the models agreed on a value outside the cut",
}


def _cost(value: Decimal | None) -> str:
    return "price unknown" if value is None else f"${value:.4f}"


def _total(usage: tuple[Usage, ...]) -> Decimal | None:
    costs = [u.cost_usd for u in usage]
    if not costs or any(c is None for c in costs):
        return None
    return sum((c for c in costs if c is not None), Decimal(0))


def _per_product(usage: tuple[Usage, ...]) -> Decimal | None:
    """What one product cost in the last run of every model; None when a run answered nothing or has no price.

    Not the total over the products: the total also holds earlier samples and runs of the same products.
    """
    total = Decimal(0)
    for u in usage:
        if u.last_run is None or not u.last_run.records or u.last_run.cost_usd is None:
            return None
        total += u.last_run.cost_usd / u.last_run.records
    return total if usage else None


def render(report: RunReport, spec: ShopifyEnrichSpec) -> str:
    steps: Mapping[str, StepResult] = {s.result.step: s.result for s in report.steps}
    skipped = [s.result.step for s in report.steps if s.skipped]

    def count(step: str, key: str) -> int:
        result = steps.get(step)
        return int(result.counts.get(key, 0)) if result else 0

    mode = report.mode + (f", n={report.sample_n}" if report.sample_n else "")
    lines = [
        "# connector-kit report: shopify_enrich",
        "",
        f"Input `{spec.input.name}`. Mode: {mode}. Started {report.started_at}, finished {report.finished_at} (UTC).",
    ]
    if skipped:
        lines.append(f"Unchanged since the last run, taken from the cache: {', '.join(skipped)}.")

    lines += [
        "",
        "## Input",
        "",
        f"- rows read: {count('read', 'rows_read')}, products: {count('read', 'products')}",
        f"- skipped, all three cells already filled: {count('read', 'skipped_filled')}"
        + (" (overwrite is on)" if spec.overwrite else ""),
        f"- to enrich: {count('read', 'to_enrich')}",
    ]
    lines += [f"- note: {n}" for n in steps["read"].notes] if "read" in steps else []

    cand = steps.get("candidates")
    if cand is not None and cand.counts.get("values"):
        lines += [
            "",
            "## Cut of the taxonomy",
            "",
            (
                f"Taxonomy {spec.taxonomy.version}; branches at level {spec.cut.level} with at least "
                f"{spec.cut.min_votes} top-1 votes{', plus cut.include' if spec.cut.include else ''}: "
                f"{cand.counts.get('branches', 0)} branches, {cand.counts.get('values', 0)} values."
            ),
            (
                f"Products whose top-1 candidate falls outside the cut: {cand.counts.get('top1_outside_cut', 0)} "
                f"(above level {spec.cut.level}: {cand.counts.get('top1_above_level', 0)})."
            ),
            "",
        ]
        lines += [f"- {n.removeprefix('branch ')}" for n in cand.notes]

    models = steps.get("models")
    if report.mode == "dry-run":
        lines += ["", "## Dry run", "", "No model was called. Estimates per model:", ""]
        lines += [f"- {n}" for n in (models.notes if models else ())]

    if models is not None and models.counts.get("unanswered"):
        lines += ["", "## No answer", ""]
        lines += [f"- {n}" for n in models.notes if n.endswith("got no answer")]
        lines += [
            "",
            (
                "The requests for these products failed (for example a timeout or a refusal). Their categories are in "
                "review as `invalid`; `Type` and `Tags` stay empty when the preferred model has no answer. The next "
                "`connector-kit run` sends them again; finished rows are not paid for twice."
            ),
        ]

    if models is not None and models.counts.get("no_text"):
        lines += [
            "",
            "## No text",
            "",
            (
                f"Products without text: {models.counts['no_text']}. Every text column is empty, so they are not sent "
                "to the models and a rerun does not change that; fill a text column in the input."
            ),
        ]

    dec = steps.get("decide")
    if dec is not None and dec.counts:
        decided = dec.counts.get("decided", 0)
        lines += [
            "",
            "## Decisions",
            "",
            f"Products decided: {decided}"
            + (" (the sample: products some model answered)" if report.mode == "sample" else ""),
            "",
            "| field | written | to review / left empty |",
            "|---|---|---|",
            (
                f"| Product category | {dec.counts.get('category_accepted', 0)} | "
                f"{dec.counts.get('category_review', 0)} to review |"
            ),
            f"| Type | {dec.counts.get('type_filled', 0)} | {dec.counts.get('type_empty', 0)} left empty |",
            f"| Tags | {dec.counts.get('tags_filled', 0)} | {dec.counts.get('tags_empty', 0)} left empty |",
        ]
        if dec.counts.get("tags_dropped"):
            lines += [
                "",
                (
                    f"Single tags dropped: {dec.counts['tags_dropped']} (Shopify tags take letters, digits and "
                    "hyphens; a tag like `3.5 GHz` is left out, the product's other tags are kept)."
                ),
            ]
        if dec.reasons:
            lines += ["", "Why a category went to review:", "", "| reason | products | meaning |", "|---|---|---|"]
            for reason in REASONS:
                if dec.reasons.get(reason):
                    lines.append(f"| {reason} | {dec.reasons[reason]} | {_REASON_TEXT[reason]} |")
        lines += [
            "",
            (
                "A category in review is not written: its cell stays as it was (blank, if the run added "
                "the column). Fill the `final` column of "
                "`review.csv` (empty takes `prefilled`, `-` leaves the cell empty), then run `connector-kit apply`."
            ),
        ]

    usage = report.usage()
    if usage:
        lines += ["", "## Cost", "", "| model | input tokens | output tokens | cost |", "|---|---|---|---|"]
        lines += [f"| {u.source} | {u.input_tokens} | {u.output_tokens} | {_cost(u.cost_usd)} |" for u in usage]
        total = _total(usage)
        lines.append(f"| total | {sum(u.input_tokens for u in usage)} | {sum(u.output_tokens for u in usage)} | "
                     f"{_cost(total)} |")
        lines += ["", "The table is what each model's job has spent so far, as pileorder counts it, "
                      "earlier runs included."]
        per_product = _per_product(usage)
        if per_product is not None:
            answered = sorted({u.last_run.records for u in usage if u.last_run})
            lines.append("")
            lines.append(f"Per 1,000 products, by the last run alone ({' / '.join(map(str, answered))} products "
                         f"answered): {_cost(per_product * 1000)}.")
            if report.mode == "sample":
                whole = count("read", "to_enrich")
                projected = _cost(per_product * whole)
                lines.append(f"Projection for the whole file ({whole} products to enrich): {projected}.")
            lines.append("On a small file this is usually too high: the first requests of a run pay the full price "
                         "of the long shared prompt, later ones may get it from the provider's cache.")

    write = steps.get("write")
    if write is not None and write.notes:
        lines += ["", "## Before you import", ""]
        lines += [f"- {n}" for n in write.notes]
        lines += [
            "",
            (
                "Shopify's import with `Overwrite products with matching handles` clears a stored value when its cell "
                "is blank, and leaves it alone when the column is missing. If these products are already in the store, "
                "export them with these columns and run on that file, or fill the blank cells before the import."
            ),
        ]
    if write is not None and write.files:
        lines += ["", "## Files", ""]
        lines += [f"- `{f}`" for f in write.files]

    if report.versions:
        lines += ["", "## Versions", ""]
        lines += [f"- {k}: {v}" for k, v in report.versions.items()]
    return "\n".join(lines) + "\n"
