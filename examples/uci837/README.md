# Example: Shopify categories, types and tags for 100 product titles

A price list of appliances, phones, cameras, TVs and processors: lowercase titles, some in German, some only a brand
and a model code. The connector fills `Product category` (Shopify product taxonomy), `Type` and `Tags`.

| file | what it is |
|---|---|
| `products_export.csv` | the input: 100 titles in the Shopify product CSV layout |
| `connector.yaml` | the spec |
| `labeling_rules.md` | how borderline products should be labelled |
| `gold.csv` | the reference category id for each product: proposed by keyword rules, reviewed with AI help, approved by the author |
| `score.py` | compares a run with `gold.csv` |
| `result/` | the output of the measured run: the filled CSV and the review sheet |

## Get the taxonomy

The taxonomy file (2.4 MB) is not in this repository. From the repository root:

```bash
mkdir -p examples/uci837/data
curl -fL -o examples/uci837/data/categories.en.json.gz \
  https://github.com/Shopify/product-taxonomy/releases/download/v2026-08/categories.en.json.gz
```

The spec pins version `2026-08`; another release is refused with a clear error.

## Score the published result

No model and no key needed:

```bash
uv run python examples/uci837/score.py examples/uci837/result
```

```text
products:            100
category written:    95
  correct:           95
  silent errors:     0
sent to review:      5 (invalid 3, disagree 2)
  prefilled correct: 5
```

## Run it yourself

Needs [Ollama](https://ollama.com) running with `mxbai-embed-large`, and a model key in the environment of the same
terminal (`OPENAI_API_KEY`; for another OpenAI-compatible endpoint also `OPENAI_BASE_URL`).

```bash
ollama pull mxbai-embed-large
uv run connector-kit check -c examples/uci837/connector.yaml
uv run connector-kit run -c examples/uci837/connector.yaml --dry-run   # estimate only, no key
uv run connector-kit run -c examples/uci837/connector.yaml             # paid
uv run python examples/uci837/score.py
```

The first run, dry or not, also embeds the 14,606 taxonomy nodes locally, once: about five minutes on a laptop. Model answers vary a little from run to run: an
earlier run of the same input wrote 92 categories, all matching the reference, and sent 8 to review.

## How to read the numbers

- The set is narrow (ten kinds of products), and `labeling_rules.md` was written while labelling this same set. Expect
  lower numbers on a wide price list full of abbreviations; measure on your own products before trusting it.
- Only the category is scored. `Type` and `Tags` have no gold labels here.
- "Correct" means the same taxonomy node as in `gold.csv`, not a parent or a neighbour.

## Source and license

The titles come from **Product Classification and Clustering** by Leonidas Akritidis, UCI Machine Learning
Repository, <https://doi.org/10.24432/C5M91Z>, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Changes: 100 of the 35,311 titles were picked (ten per category of the dataset, harder cases included on purpose) and
put into the Shopify CSV layout with `p-<product id>` as the handle; the other columns of the dataset were left out.
The Shopify categories in `gold.csv` are not part of the dataset; they were added for this example.

Category names and ids: [Shopify product taxonomy](https://github.com/Shopify/product-taxonomy), MIT, version 2026-08.
