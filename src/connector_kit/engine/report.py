"""Generic markdown report: steps, counts, usage, versions. A recipe may render its own instead."""

from __future__ import annotations

from decimal import Decimal

from connector_kit.core import RunReport


def _cost(value: Decimal | None) -> str:
    return "price unknown" if value is None else f"${value:.4f}"


def render_report(report: RunReport) -> str:
    mode = report.mode + (f", n={report.sample_n}" if report.sample_n else "")
    lines = [
        f"# connector-kit report: {report.scenario}",
        "",
        f"Mode: {mode}. Started {report.started_at}, finished {report.finished_at} (UTC).",
        "",
        "## Steps",
        "",
        "| step | state | counts | notes |",
        "|---|---|---|---|",
    ]
    for run in report.steps:
        r = run.result
        counts = ", ".join(f"{k}: {v}" for k, v in r.counts.items()) or "-"
        notes = "; ".join(r.notes) or "-"
        lines.append(f"| {r.step} | {'skipped (unchanged)' if run.skipped else 'ran'} | {counts} | {notes} |")

    reasons: dict[str, int] = {}
    for run in report.steps:
        for k, v in run.result.reasons.items():
            reasons[k] = reasons.get(k, 0) + v
    if reasons:
        lines += ["", "## Reasons", "", "| reason | count |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in sorted(reasons.items())]

    usage = report.usage()
    if usage:
        lines += ["", "## Usage", "", "| source | input tokens | output tokens | cost |", "|---|---|---|---|"]
        lines += [f"| {u.source} | {u.input_tokens} | {u.output_tokens} | {_cost(u.cost_usd)} |" for u in usage]
        costs = [u.cost_usd for u in usage]
        total = None if any(c is None for c in costs) else sum((c for c in costs if c is not None), Decimal(0))
        lines.append(f"| total | {sum(u.input_tokens for u in usage)} | {sum(u.output_tokens for u in usage)} | "
                     f"{_cost(total)} |")

    if report.versions:
        lines += ["", "## Versions", ""]
        lines += [f"- {k}: {v}" for k, v in report.versions.items()]
    return "\n".join(lines) + "\n"
