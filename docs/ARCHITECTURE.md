# connector-kit: architecture

How the kit is shaped: levels, sockets, the engine and where planned parts plug in.

> **Status: 0.1.** Built: the frame. `core` (types, sockets, registries, errors), the spec base
> and `Kit` (YAML compiled into a frozen spec, unknown keys rejected), the `engine` (steps, work dir,
> skip by hash, report), the CLI (`check`, `run`, `sample`, `apply`, `scenarios`), `run_connector()`, and the
> import contracts. Capabilities: `trees` (taxonomy loading, embedders `ollama` and `fake`, a cached node
> index, candidates, the cut, checks; see its README); `formats` (the Shopify product CSV: one record per
> product, old and current header names, a byte-identical round trip, a target column added only when filled);
> `models` (the `pileorder` enricher: a job per model as files, `scan`, `run` or `sample`, `export`, the cost from
> `pileorder status --json`; a `fake` enricher for tests); `consensus` (one verdict per record from N answers).
> The `shopify_enrich` recipe: five steps, `review.csv`, its own `report.md`, `apply`, `sample` and `--dry-run`.
> Run `connector-kit scenarios` for the current state of every part.

## Idea

A connector moves the same data from one system's format to another's. It is a part plugged into someone
else's pipeline (n8n, cron, a script): no UI, no scheduler, no storage of its own. A connector for one pair of systems is a
**recipe** (code) plus a **spec** (YAML parameters), built from independent **capabilities**.

The whole frame is built in 0.1; only what the first recipe needs is filled. Every planned part is registered by
name with the version it is planned for, and fails fast with that version when asked for.

## Levels

```mermaid
graph TD
    X["n8n · cron · a person"] --> CLI["connector-kit CLI"]
    P["Python code"] --> API["run_connector()<br/>experimental until 1.0"]
    CLI --> KIT["Kit<br/>compiles the spec, wires the parts"]
    API --> KIT
    Y["spec (YAML)<br/>parameters only"] --> KIT
    KIT --> ENG["engine<br/>runs a recipe: steps, work dir, cache, report"]
    IN["input files"] --> ENG
    ENG --> OUT["output files · review.csv · report.md"]
    ENG --> SC["scenarios/<br/>recipes in code"]
    SC --> CAP["capabilities/<br/>formats · trees · models · consensus · rules* · drift*"]
    CAP --> CORE["core<br/>types, sockets, registries"]
    CAP --> FORKS["forks<br/>ollama · pileorder CLI · csv"]
```

`*` a registered stub. Arrows show who calls whom; `engine` reaches recipes through the registry, not by import.

Imports only go down. The rules, each one a contract in `pyproject.toml` checked by `lint-imports` and by the
test suite:

1. `core` imports nothing else from the package.
2. Capabilities do not import each other; they speak only `core` types.
3. `capabilities/trees` imports nothing from `connector_kit`, not even `core`: own types, own `Embedder`
   protocol, plain data out. It is the border of a future separate package; a recipe translates its types to `core`.
4. `engine` does not import `scenarios`; it gets recipes from the registry. `engine` and `scenarios` are siblings.
5. External things are forks behind sockets: the embedder `ollama` (local), the enricher `pileorder` (its CLI and
   files), the format `csv`. Planned forks, capabilities, formats and recipes are registered as stubs.

## Parts

- **`core`**: frozen types (`Record`, `Records`, `Table`, `ValueList`, `FieldRequest`, `Answer`, `Answers`,
  `Usage`, `Verdict`, `ReviewItem`, `RunMode`), sockets (`Reader`, `Writer`, `Enricher`), registries
  (`SCENARIOS`, `CAPABILITIES`, `FORMATS`, `ENRICHERS`, `EMBEDDERS`), errors, the spec base `ConnectorSpec`, and
  what a recipe is to the engine (`Recipe`, `Step`, `StepContext`, `StepResult`, `RunReport`).
- **`wiring.py`**: the one place that registers every part, ready or planned with its version.
- **`scenarios/`**: recipes in code. A recipe declares its spec class (a subclass of `ConnectorSpec`), the parts it
  needs, extra checks, and its steps.
- **`engine/`**: runs the steps of a recipe in order. Each step writes into `work_dir/<step>/`. Its cache key chains
  the spec hash (parameters and the content of every file the spec points to, output and work dirs excluded), the
  run mode, the step name and version, and the previous step's key. A rerun skips steps whose key is unchanged; a
  failed step leaves no key, nor does a step whose result is not complete (a model left rows without an answer), and
  the steps after a step that ran always run. A step marked `always` runs every time (its files live outside the
  work dir, a person may have moved them). At the end it writes `report.md` (the recipe may render its own).
- **`kit.py`**: `Kit.from_file()` reads YAML, picks the recipe by `scenario`, validates with Pydantic (an unknown
  key is an error that names the key), resolves paths against the spec file. `check()` validates files and parts
  with no network; `run()`, `sample(n)`, `dry_run()`, `apply(review)`.
- **`cli.py`**, **`api.py`**: thin wrappers. Exit codes: 0 ok, 1 config error, 2 run error.

## Spec

YAML holds parameters only: no steps, no expressions. The steps are the recipe's code. Example for
`shopify_enrich`: [examples/uci837/connector.yaml](../examples/uci837/connector.yaml).

## Recipe `shopify_enrich` (0.1)

A Shopify product import CSV in; the same CSV out with `Product category`, `Type` and `Tags` filled, plus
`review.csv` (what a person must check, with both model answers and the reason) and `report.md`.

Steps, each in its own folder of the work dir:

1. `read` (`formats`): the CSV, one record per product. A product whose three target cells are all filled is
   skipped unless `overwrite: true`; otherwise only empty cells are written. The description loses its HTML and is
   cut to `body_max_words`. A row with more cells than the header, or a repeated column the kit uses, is a config
   error: its values could land in the wrong column.
2. `candidates` (`trees`): the top-1 node per product by embeddings, then the cut: branches at `cut.level` with
   at least `cut.min_votes` votes, plus `cut.include`. An empty cut is a config error that says what to change.
   The taxonomy file's version must match `taxonomy.version`.
3. `models`: one enricher job per model with the fields `category` (enum over the cut, escape `Other`), `type`
   and `tags`; the instructions are a fixed text plus `labeling_rules`. Jobs live in `work_dir/jobs/<model>/`,
   outside the step folder, so the enricher's own resume survives reruns: a sample before a run, or a rerun after a
   change, never pays twice for a finished row. Rows that failed in the last run are counted in the report and sent again
   by the next run; products with no text are never sent and are counted apart. After a full run with other settings a
   sample stops with an error instead of returning old answers. A new cut makes pileorder stop and say so; `pileorder.force: true` redoes those rows.
4. `decide` (`consensus`, `trees`): all models agree on a value in the cut, the category is written; anything else
   goes to review with a reason (`disagree`, `other_one`, `other_all`, `invalid`), prefilled with the preferred
   model's answer when it is a valid category, with a hint when an answer is valid in the full taxonomy but outside
   the cut. `Type` and `Tags` come from the preferred model when its answer passed every check. Tags are
   cleaned one by one to Shopify's rule (letters, digits, hyphens): accents are removed, a tag that needs a symbol
   (`3.5 GHz`) is dropped and counted in the report, the other tags stay.
5. `write` (`formats`, always runs): the CSV with only the decided cells changed, and `review.csv`
   (`handle, title, field, <one column per model>, prefilled, reason, hint, final`). A sample writes to
   `out/sample/`, a dry run writes nothing. A target column the input does not have is added when some product gets a
   value; the report then says how many products are blank in it, because an overwrite import clears those values.

`report.md`: rows and products read, skipped, the cut, what was written and why categories went to review, tokens
and cost per model, versions. The table shows everything the jobs have spent, earlier runs included; the cost per
1,000 products (and, on a sample, the projection for the whole file) is taken from the last run alone, and left out
when that run had nothing new to answer.

`apply` (separate command): takes the CSV of the last run and a worked `review.csv`: `final`, or `prefilled` when
`final` is empty, `-` to leave the cell empty. Every value is checked against the full taxonomy; if one is not a
category, nothing is written and the rows are listed. The result goes to `out/final/`.
