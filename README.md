# connector-kit

Build connectors from their data format to yours. The same data lives in two systems in different formats,
and a person retypes rows by hand; a connector does that move. It is a part you plug into your own pipeline
(n8n, cron, a script): a recipe in code, parameters in YAML, AI on every row through
[pileorder](https://github.com/01egP/pileorder), and a review sheet for what needs a person.

> **Status: 0.1.** One recipe works end to end: `shopify_enrich`. This README lists only what works today;
> `connector-kit scenarios` shows every part, ready or planned.

## What `shopify_enrich` does

A Shopify product CSV goes in; the same CSV comes out with `Product category`, `Type` and `Tags` filled.

1. Local embeddings pick the branches of the Shopify taxonomy (14,606 categories) that fit your products, so the
   models choose from a short list (about a thousand in the demo) instead of all of them.
2. Two or more models label every product independently.
3. Where they agree, the category is written. Where they do not, the cell stays as it was and the product goes to
   `review.csv` with every answer, the reason and a prefilled suggestion.
4. `Type` and `Tags` come from the model you prefer; tags are cleaned to Shopify's rule.

Cells that are already filled are not touched, and every row that did not change is written back byte for byte.

## Demo: 100 product titles

[`examples/uci837/`](https://github.com/01egP/connector-kit/tree/main/examples/uci837) is a complete job on an open
dataset, with a reference category for every product (labelled with AI help, approved by the author). Models
`gpt-6-luna` and `gpt-6-sol` (`reasoning_effort: low`), December 2026:

| | |
|---|---|
| Category written | 95 of 100, all 95 match the reference |
| Sent to review | 5, the prefilled suggestion matches in all 5 |
| `Type` / `Tags` filled | 100 / 92 (not scored: no gold labels) |
| Cost of the run | $0.34 for the 100 products, both models, by pileorder's price table |

This is a narrow set with labeling rules written for it, so treat it as a demo and not as a promise for your price
list. A large part of the cost is the long shared prompt at the start of a run, so a small file costs more per
product than a larger one (see the 800-product run below).

### A harder price list

The same two models on 100 rows of a real, wide price list full of abbreviations (electrical, hand and power tools,
lighting, safety gear), compared with reference categories fixed before the run. The data is not in this repository:

| | |
|---|---|
| Category written | 65 of 100: 55 match the reference, **10 differ and were not flagged** |
| Sent to review | 35, the prefilled suggestion matches in 14 |
| Cost of the run | $0.26 for the 100 products, both models |

The reference was labelled with AI help from the same abbreviated text, so read this as agreement with those labels,
not as verified accuracy. Some of the 10 are clear errors, others are a question of level or style. In 4 of them the
reference category was not on the short list the models chose from; `cut.include` adds the branches you know you need.
On a list like that expect results closer to this than to the demo, and check a sample of the written categories
before you import them.

A later run took 800 products from the same price list, 100 of them with a reference category:

| | |
|---|---|
| Category written | 547 of 800 |
| Sent to review | 253 of 800 |
| The 100 with a reference | 54 match, **10 differ and were not flagged**, 36 sent to review |
| Cost of the run | $0.91 for the 800 products, both models |

That is $1.14 per 1,000 products. A run on 400 products came to $1.12 per 1,000, so between these two sizes the price
per product did not fall any further. Files of 1,000 products and more have not been measured.

## Install

```bash
uv tool install connector-kit   # or: pipx install connector-kit
```

This gives you the `connector-kit` command; pileorder comes with it. The demo files are only in the repository, so to
try the demo use the quick start below.

## Quick start

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) for the local embeddings, and
a key for the models (OpenAI, or any OpenAI-compatible endpoint via `OPENAI_BASE_URL`).

```bash
git clone https://github.com/01egP/connector-kit.git
cd connector-kit
uv sync
ollama pull mxbai-embed-large
mkdir -p examples/uci837/data
curl -fL -o examples/uci837/data/categories.en.json.gz \
  https://github.com/Shopify/product-taxonomy/releases/download/v2026-08/categories.en.json.gz
```

Check the spec and estimate the cost; neither command needs a key:

```bash
uv run connector-kit check -c examples/uci837/connector.yaml
uv run connector-kit run -c examples/uci837/connector.yaml --dry-run
```

Then run it:

```bash
export OPENAI_API_KEY=...
uv run connector-kit sample -c examples/uci837/connector.yaml --n 20   # optional: a small paid try first
uv run connector-kit run -c examples/uci837/connector.yaml
uv run python examples/uci837/score.py
```

Results are in `examples/uci837/out/`: the filled CSV, `review.csv` and `report.md` (counts, review reasons, tokens
and cost). Finished rows are not paid for twice: a full run reuses the sample, and a rerun reuses the run
and sends only the rows that got no answer (the report counts them).

## Your own products

Export products from Shopify as CSV, copy `connector.yaml` next to the file and change `input`, `taxonomy.file` and
`labeling_rules`. With the installed command, leave out `uv run`. The keys you are most likely to need:

| key | meaning |
|---|---|
| `text_columns` | what the models read; default `Title`, `Vendor`, `Description` |
| `labeling_rules` | a text file with your rules for borderline products; leave the key out if you have none |
| `cut.include` | taxonomy branches to always offer, by path or id |
| `cut.min_votes` | how many products a branch needs to be offered; default 2 |
| `models`, `prefer` | two or more models, and the one trusted for `Type`, `Tags` and suggestions |
| `overwrite` | `true` also replaces cells that are already filled; default `false` |
| `pileorder.force` | `true` pays again for rows done with an earlier config; set it for one run, then remove it |

## Review

Open `review.csv` and fill the `final` column: a category path or id, empty to accept `prefilled`, `-` to leave the
product without a category. Then:

```bash
uv run connector-kit apply -c connector.yaml --review out/review.csv
```

A sheet saved with semicolons is read too. The result goes to `out/final/`. If any value is not a category of the
taxonomy, nothing is written and the rows are listed.

## From a scheduler or Python

The CLI is the stable interface: exit code 0 is ok, 1 a config error, 2 a run error. From Python (experimental
until 1.0):

```python
from connector_kit.api import run_connector

report = run_connector("connector.yaml")
print(report.summary())
```

## Limits

- Models can agree on a wrong category, and nobody is asked to look at it then. Spot-check the written ones.
- The text columns you choose are sent to the model provider you configure. Embeddings stay local.
- If the input has no `Product category`, `Type` or `Tags` column, the output gets it, with blank cells for products
  without a value. Shopify's import with "Overwrite products with matching handles" clears stored values where a cell
  is blank. The report warns about it; export products with these columns to avoid it.
- CSV only. Nothing is uploaded to Shopify: you import the file yourself.
- No UI, scheduler or storage of its own, by design.

## Development

```bash
uv sync
uv run pytest
uv run lint-imports
uv run ruff check .      # linter
uv run pyright           # types
```

CI runs the linter, the type check and the tests on every pull request.

The design is in [docs/ARCHITECTURE.md](https://github.com/01egP/connector-kit/blob/main/docs/ARCHITECTURE.md).

## License

[MIT](https://github.com/01egP/connector-kit/blob/main/LICENSE). The demo titles come from an open dataset under
CC BY 4.0; the source and the changes are in the
[README of the example](https://github.com/01egP/connector-kit/tree/main/examples/uci837#source-and-license).
