"""The steps of `shopify_enrich`. Each writes its files into its own folder of the work dir.

  read        the CSV -> products to enrich (all three cells filled and no overwrite: skipped)
  candidates  top-1 taxonomy node per product by embeddings, then the cut of branches (the models' value list)
  models      one enricher job per model on the cut; jobs live in `work/jobs/<model>/`, outside the step, so a
              rerun, a sample before a run or a new cut never pays twice for a finished row
  decide      consensus on the category, checks against the cut and the full tree, Type and Tags from `prefer`
  write       the CSV, `review.csv` (and nothing on a dry run); always runs, its files live outside the work dir
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from connector_kit.capabilities import formats, trees
from connector_kit.core import (
    EMBEDDERS,
    ENRICHERS,
    Answer,
    Answers,
    ConfigError,
    Enricher,
    Record,
    Records,
    RunError,
    RunMode,
    StepContext,
    StepResult,
    Table,
    Usage,
    ValueList,
)
from connector_kit.scenarios.shopify_enrich import texts
from connector_kit.scenarios.shopify_enrich.decide import Product, decide
from connector_kit.scenarios.shopify_enrich.spec import ModelSpec, ShopifyEnrichSpec

RECORDS = "records.json"
CUT = "cut.json"
DECISIONS = "decisions.json"
REVIEW = "review.csv"
SAMPLE_DIR = "sample"
FINAL_DIR = "final"
JOBS = "jobs"
CACHE = "cache"
TITLE = "Title"
NO_ANSWER = "got no answer"


def spec_of(ctx: StepContext) -> ShopifyEnrichSpec:
    assert isinstance(ctx.spec, ShopifyEnrichSpec)
    return ctx.spec


# -- parts the recipe plugs in (tests replace `make_enricher`)


def make_embedder(spec: ShopifyEnrichSpec) -> trees.Embedder:
    cls: Any = EMBEDDERS.get(spec.embedder.provider)
    if spec.embedder.provider == "ollama":
        return cls(spec.embedder.model, spec.embedder.url)
    return cls()


def make_enricher(model: ModelSpec, spec: ShopifyEnrichSpec) -> Enricher:
    cls: Any = ENRICHERS.get("pileorder")
    return cls(
        model.name,
        reasoning_effort=model.reasoning_effort,
        chunk_size=spec.pileorder.chunk_size,
        force=spec.pileorder.force,
    )


def job_dir(spec: ShopifyEnrichSpec, model: str) -> Path:
    """Where a model's job lives: outside every step folder, so the enricher's own resume survives reruns."""
    return spec.work_dir / JOBS / (re.sub(r"[^A-Za-z0-9._-]+", "_", model).strip("_") or "_")


def load_tree(spec: ShopifyEnrichSpec) -> trees.Tree:
    try:
        tree = trees.load_shopify(spec.taxonomy.file, cache_dir=spec.work_dir / CACHE)
    except ValueError as e:
        raise ConfigError(f"taxonomy.file: {e}") from None
    if tree.version != spec.taxonomy.version:
        raise ConfigError(
            f"taxonomy.version: the spec says '{spec.taxonomy.version}', the file {spec.taxonomy.file.name} "
            f"is '{tree.version}'; download the release the spec names, or change the version"
        )
    return tree


# -- files between steps


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def answers_json(a: Answers) -> dict[str, Any]:
    return {
        "source": a.source,
        "items": [
            {"id": i.record_id, "field": i.field, "value": list(i.value) if isinstance(i.value, tuple) else i.value,
             "flags": list(i.flags)}
            for i in a.items
        ],
    }


def answers_from_json(data: Mapping[str, Any]) -> Answers:
    items = []
    for i in data["items"]:
        value = i["value"]
        items.append(Answer(i["id"], i["field"], tuple(value) if isinstance(value, list) else value, tuple(i["flags"])))
    return Answers(data["source"], tuple(items))


def _columns(table: Any) -> dict[str, str]:
    """Casefolded column name -> the name records use for it (current names for aliased columns)."""
    names = formats.resolve(table.header)
    return {name.strip().casefold(): name for name in names}


# -- steps


def read_step(ctx: StepContext) -> StepResult:
    spec = spec_of(ctx)
    table = formats.ShopifyCsv().read(spec.input)
    columns = _columns(table)
    text_keys = {c: columns.get(c.casefold()) for c in spec.text_columns}
    missing = [c for c, k in text_keys.items() if k is None]
    if len(missing) == len(text_keys):
        raise ConfigError(
            f"text_columns: none of {', '.join(spec.text_columns)} is in {spec.input.name}; "
            f"its columns: {', '.join(table.header)}"
        )
    target_keys = {f: columns.get(col.casefold()) for f, col in texts.COLUMNS.items()}
    title_key = columns.get(TITLE.casefold())

    products, skipped = [], 0
    for r in table.records:
        writable = {
            f: spec.overwrite or key is None or not r.fields.get(key, "").strip() for f, key in target_keys.items()
        }
        if not any(writable.values()):
            skipped += 1
            continue
        cells = {
            c: texts.clean(r.fields.get(k, ""), spec.body_max_words if c.casefold() == texts.BODY.casefold() else None)
            for c, k in text_keys.items()
            if k is not None
        }
        products.append(
            {
                "id": r.id,
                "title": r.fields.get(title_key, "") if title_key else "",
                "texts": cells,
                "writable": writable,
            }
        )
    write_json(ctx.step_dir / RECORDS, {"text_columns": [c for c in spec.text_columns if c not in missing],
                                        "products": products})
    notes = tuple(f"text column '{c}' is not in the file" for c in missing)
    return StepResult(
        "read",
        counts={
            "rows_read": formats.rows_read(table),
            "products": len(table.records),
            "skipped_filled": skipped,
            "to_enrich": len(products),
        },
        notes=notes,
        files=(RECORDS,),
    )


def candidates_step(ctx: StepContext) -> StepResult:
    spec = spec_of(ctx)
    products = read_json(ctx.step_path("read") / RECORDS)["products"]
    tree = load_tree(spec)
    if not products:
        write_json(ctx.step_dir / CUT, {"tree_version": tree.version, "branches": [], "nodes": [], "values": []})
        return StepResult("candidates", counts={"branches": 0, "values": 0}, notes=("nothing to enrich",),
                          files=(CUT,))
    try:
        index = trees.NodeIndex(tree, make_embedder(spec), cache_dir=spec.work_dir / CACHE)
        found = index.candidates([texts.query_text(p["texts"]) for p in products], k=1)
    except trees.EmbedderError as e:
        raise RunError(f"embedder '{spec.embedder.provider}': {e}") from None
    top1 = [c[0].id if c else None for c in found]
    try:
        c = trees.cut(tree, top1, level=spec.cut.level, min_votes=spec.cut.min_votes, include=spec.cut.include)
    except ValueError as e:
        raise ConfigError(f"cut: {e}") from None
    if not c.nodes:
        raise ConfigError(
            f"cut: no branch at level {spec.cut.level} got {spec.cut.min_votes} votes from {len(products)} products, "
            "so the models would have nothing to choose from; lower cut.min_votes or add branches to cut.include"
        )
    outside = sum(1 for t in top1 if t is None or t not in c)
    votes = dict(c.votes)
    branches = [
        {"id": b, "path": tree.node(b).path, "votes": votes.get(b, 0), "included": b in c.included} for b in c.branches
    ]
    write_json(
        ctx.step_dir / CUT,
        {
            "tree_version": tree.version,
            "branches": branches,
            "nodes": sorted(c.nodes),
            "values": c.values(tree),
            "top1": {p["id"]: t for p, t in zip(products, top1, strict=True)},
        },
    )
    notes = tuple(f"branch {b['path']} ({b['votes']} votes{', included' if b['included'] else ''})" for b in branches)
    return StepResult(
        "candidates",
        counts={"branches": len(branches), "values": len(c.nodes), "top1_outside_cut": outside,
                "top1_above_level": c.above_level},
        notes=notes,
        files=(CUT,),
    )


def models_step(ctx: StepContext) -> StepResult:
    spec = spec_of(ctx)
    data = read_json(ctx.step_path("read") / RECORDS)
    products = data["products"]
    if not products:
        return StepResult("models", notes=("nothing to enrich",))
    cut = read_json(ctx.step_path("candidates") / CUT)
    records = Records(tuple(Record(p["id"], p["texts"]) for p in products))
    values = ValueList(tuple(cut["values"]), f"Shopify taxonomy {cut['tree_version']}, cut")
    rules = spec.labeling_rules.read_text(encoding="utf-8") if spec.labeling_rules else None
    requests = texts.requests(values, spec.tags.max_items)
    instructions = texts.instructions(rules)

    usage: list[Usage] = []
    notes: list[str] = []
    files: list[str] = []
    with_text = {r.id for r in records if any(v.strip() for v in r.fields.values())}
    no_text = len(records) - len(with_text)
    unanswered = 0
    complete = True
    for i, model in enumerate(spec.models):
        enricher = make_enricher(model, spec)
        job = job_dir(spec, model.name)
        enricher.build(job, records, data["text_columns"], requests, instructions)
        enricher.run(job, ctx.mode, sample_n=ctx.sample_n)
        if ctx.mode is RunMode.DRY_RUN:
            notes.append(f"{model.name}: {_dry_run_summary(job)}")
            continue
        answers, spent = enricher.collect(job)
        name = f"answers_{i}.json"
        write_json(ctx.step_dir / name, answers_json(answers))
        files.append(name)
        usage.append(spent)
        answered = {a.record_id for a in answers.items}
        notes.append(f"{model.name}: {len(answered)} products answered")
        last = spent.last_run
        # pileorder sends one of several products with the same text, so its count of failed rows leaves out the copies.
        # A sample has only that count: its products are not known, and earlier answers would hide its failures.
        if ctx.mode is RunMode.RUN:
            missing, at_least = len(with_text - answered), ""
        else:
            missing, at_least = (last.failed if last is not None else 0), "at least "
        if missing:
            notes.append(f"{model.name}: {at_least}{missing} products {NO_ANSWER}")
            unanswered += missing
        if last is not None and last.failed:
            # A run sends only the failed rows again. A sample would pay for all its rows, so it is repeated only
            # when it answered nothing.
            complete = complete and ctx.mode is RunMode.SAMPLE and last.records > 0
    counts = {"models": len(spec.models)}
    if unanswered:
        counts["unanswered"] = unanswered
    if no_text:
        counts["no_text"] = no_text
    return StepResult("models", counts=counts, usage=tuple(usage), notes=tuple(notes), files=tuple(files),
                      complete=complete)


def _dry_run_summary(job: Path) -> str:
    log = job / f"{RunMode.DRY_RUN.value}.log"
    lines = [ln.strip() for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip()] if log.is_file() else []
    return " ".join(lines[-3:]) if lines else "prepared, no estimate printed"


def decide_step(ctx: StepContext) -> StepResult:
    spec = spec_of(ctx)
    if ctx.mode is RunMode.DRY_RUN:
        return StepResult("decide", notes=("dry run: no answers to decide on",))
    products = read_json(ctx.step_path("read") / RECORDS)["products"]
    if not products:
        write_json(ctx.step_dir / DECISIONS, {"updates": {}, "review": []})
        return StepResult("decide", files=(DECISIONS,))
    cut = read_json(ctx.step_path("candidates") / CUT)
    sources = [answers_from_json(read_json(ctx.step_path("models") / f"answers_{i}.json"))
               for i in range(len(spec.models))]
    result = decide(
        [Product(p["id"], p["title"], p["writable"]) for p in products],
        sources,
        prefer=spec.prefer,
        tree=load_tree(spec),
        cut_nodes=frozenset(cut["nodes"]),
        category_format=spec.category_format,
        max_tags=spec.tags.max_items,
        answered_only=ctx.mode is RunMode.SAMPLE,
    )
    titles = {p["id"]: p["title"] for p in products}
    write_json(
        ctx.step_dir / DECISIONS,
        {
            "updates": result.updates,
            "review": [
                {"id": r.record_id, "title": titles.get(r.record_id, ""), "field": r.field,
                 "answers": {k: _cell(v) for k, v in r.answers.items()}, "prefilled": _cell(r.prefilled),
                 "reason": r.reason, "hint": r.hint}
                for r in result.review
            ],
        },
    )
    return StepResult("decide", counts=dict(result.counts), reasons=dict(result.reasons), files=(DECISIONS,))


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(value)
    return str(value)


def output_dir(spec: ShopifyEnrichSpec, mode: RunMode) -> Path:
    return spec.output_dir / SAMPLE_DIR if mode is RunMode.SAMPLE else spec.output_dir


def review_header(models: Sequence[str]) -> list[str]:
    return ["handle", "title", "field", *models, "prefilled", "reason", "hint", "final"]


def blank_warnings(table: Table, updates: Mapping[str, Mapping[str, str]]) -> tuple[str, ...]:
    """One note per column the output adds with blank cells: an overwrite import would clear those values."""
    return tuple(
        f"column '{name}' was not in the input; it is added, and blank for {blank} of {len(table.records)} products"
        for name, blank in formats.added_columns(table, updates).items()
        if blank
    )


def write_step(ctx: StepContext) -> StepResult:
    spec = spec_of(ctx)
    if ctx.mode is RunMode.DRY_RUN:
        return StepResult("write", notes=("dry run: nothing written",))
    decisions = read_json(ctx.step_path("decide") / DECISIONS)
    out = output_dir(spec, ctx.mode)
    csv_path, review_path = out / spec.input.name, out / REVIEW
    reader = formats.ShopifyCsv()
    table = reader.read(spec.input)
    reader.write(table, decisions["updates"], csv_path)
    models = [m.name for m in spec.models]
    rows = [
        [r["id"], r["title"], r["field"], *(r["answers"].get(m, "") for m in models), r["prefilled"], r["reason"],
         r["hint"], ""]
        for r in decisions["review"]
    ]
    formats.write_sheet(review_path, review_header(models), rows)
    return StepResult(
        "write",
        counts={"products_changed": len(decisions["updates"]), "review_rows": len(rows)},
        notes=blank_warnings(table, decisions["updates"]),
        files=(str(csv_path), str(review_path)),
    )
