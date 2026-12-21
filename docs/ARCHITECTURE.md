# connector-kit: architecture

How the kit is shaped: levels, sockets, the engine and where planned parts plug in.

> **Status (0.1 in progress).** Built: the frame. `core` (types, sockets, registries, errors), the spec base
> and `Kit` (YAML compiled into a frozen spec, unknown keys rejected), the `engine` (steps, work dir,
> skip by hash, report), the CLI (`check`, `run`, `sample`, `apply`, `scenarios`), `run_connector()`, and the
> import contracts. Capabilities: `trees` (taxonomy loading, embedders `ollama` and `fake`, a cached node
> index, candidates, the cut, checks; see its README); `formats` (the Shopify product CSV: one record per
> product, old and current header names, a byte-identical round trip, a target column added only when filled);
> `models` (the `pileorder` enricher: a job per model as files, `scan`, `run` or `sample`, `export`, the cost from
> `pileorder status --json`; a `fake` enricher for tests); `consensus` (one verdict per record from N answers).
> The `shopify_enrich` recipe accepts and checks its spec; its steps are filled during 0.1. Run
> `connector-kit scenarios` for the current state of every part.

## Idea

A connector moves the same data from one system's format to another's. It is a part plugged into someone
else's pipeline (n8n, cron, a script): no UI, no scheduler, no storage of its own. A connector for one client is a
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
  failed step leaves no key. At the end it writes `report.md` (the recipe may render its own).
- **`kit.py`**: `Kit.from_file()` reads YAML, picks the recipe by `scenario`, validates with Pydantic (an unknown
  key is an error that names the key), resolves paths against the spec file. `check()` validates files and parts
  with no network; `run()`, `sample(n)`, `dry_run()`, `apply(review)`.
- **`cli.py`**, **`api.py`**: thin wrappers. Exit codes: 0 ok, 1 config error, 2 run error.

## Spec

YAML holds parameters only: no steps, no expressions. The steps are the recipe's code. Example for
`shopify_enrich`: [tests/data/shopify_enrich.yaml](../tests/data/shopify_enrich.yaml).

## Recipe `shopify_enrich` (0.1)

A Shopify product import CSV in; the same CSV out with `Product category`, `Type` and `Tags` filled, plus
`review.csv` (what a person must check, with both model answers and the reason) and `report.md`.

1. `formats`: read the CSV, one record per product.
2. `trees`: candidates by embeddings for every product, a cut of the taxonomy by branch votes.
3. `models`: one enricher job per model, the cut as the value list.
4. `consensus` on the category: agreement inside the cut is accepted; everything else goes to review.
5. `Type`, `Tags`: from the preferred model.
6. `formats`: write the CSV, `review.csv`, `report.md`.
7. `apply` (separate command): move a worked review sheet into the final CSV, checked against the full tree.
