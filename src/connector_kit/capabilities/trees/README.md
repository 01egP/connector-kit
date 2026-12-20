# trees

Work with large value trees (a product taxonomy, a classifier) when a field must take one node of the tree.

Status: planned for 0.1, not filled yet.

## Rule

This package imports nothing from `connector_kit`, not even `core`. It has its own types and its own
`Embedder` protocol and returns plain data. A recipe translates between them and the `core` types. This keeps
`trees` ready to become a separate package.

## Planned public API (0.1)

- `load_shopify(path) -> Tree`: read the Shopify product taxonomy release file.
- `Embedder` protocol: `embed(texts) -> float32 matrix`; forks `ollama` (local) and `fake` (tests).
- `candidates(texts, k)`: top-k nodes per text by cosine similarity; node index cached on disk.
- `cut(top1, level, min_votes, include) -> Cut`: branches at `level` with enough top-1 votes, plus `include`;
  values are all nodes inside those branches, without their ancestors.
- `check(path_or_id)`: `in_cut`, `in_tree` or `unknown`, plus id and path lookups.

Types: `Tree`, `Node`, `Candidate`, `Cut`.
