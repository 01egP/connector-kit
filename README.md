# connector-kit

Build connectors from their data format to yours. The same data lives in two systems in different formats,
and a person retypes rows by hand; a connector does that move. It is a part you plug into your own pipeline
(n8n, cron, a script): a recipe in code, parameters in YAML, AI on every row through
[pileorder](https://github.com/01egP/pileorder), and a review sheet for what needs a person.

**Status: 0.1 in progress.** The frame and the capabilities are built: `trees` (taxonomy cut by local
embeddings), `formats` (Shopify product CSV, byte-identical round trip), `models` (pileorder jobs, cost from
`pileorder status --json`) and `consensus`; the first recipe (`shopify_enrich`: a Shopify product import
CSV with `Product category`, `Type` and `Tags` filled, a review sheet and a report) runs end to end on scripted
answers; the first run on live models, the demo and the quick start come next. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Development

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run connector-kit scenarios
```
