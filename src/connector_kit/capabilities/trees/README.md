# trees

Work with large value trees (a product taxonomy, a classifier) when a field must take one node of the tree.
A model cannot choose well from 15 000 values in one prompt, and a list it chooses from must still accept a
precise answer. `trees` narrows the tree to the few branches a given input touches (a cut), then checks
answers against the cut and against the full tree.

## Rule

This package imports nothing from `connector_kit`, not even `core` (relative imports only). It has its own
types and its own `Embedder` protocol and returns plain data. A recipe translates between them and the `core`
types. This keeps `trees` ready to become a separate package. Its only outside dependency is `numpy`.

## Public API

```python
from connector_kit.capabilities.trees import NodeIndex, OllamaEmbedder, check, cut, load_shopify

tree = load_shopify("categories.en.json.gz", cache_dir="work/trees")   # Shopify taxonomy release file
index = NodeIndex(tree, OllamaEmbedder("mxbai-embed-large"), cache_dir="work/trees")
cands = index.candidates(product_texts, k=20)                         # top-k nodes per text, best first
c = cut(tree, [c[0].id if c else None for c in cands], level=2, min_votes=2, include=[])
values = c.values(tree)                                                # full paths: the list for a model
check(tree, answer, c).status                                          # "in_cut" | "in_tree" | "unknown"
```

- `load_shopify(path, cache_dir=None) -> Tree`: reads the release file (`categories.json`, plain or gzipped).
  Node id is the tail of the gid (`hg-11-7-41`), path is `full_name`, roots have level 0. With `cache_dir`, a
  compact copy keyed by the file content is kept and read next time. The tree version is the file's `version`.
- `Tree`: `node`, `find` (short id, gid or full path, case and spacing around `>` ignored), `children`,
  `ancestors`, `ancestor_at(id, level)`, `subtree`, `ids()` (sorted).
- `Embedder` protocol: `name` (part of cache keys) and `embed(texts, kind="document" | "query") -> float32
  matrix`. Forks: `OllamaEmbedder` (a local Ollama, `POST /api/embed`; known query/document prefixes are
  applied by model name) and `FakeEmbedder` (deterministic, for tests).
- `NodeIndex(tree, embedder, cache_dir=None)`: embeds every node's full path once. On disk the node vectors
  are keyed by (tree version, embedder name) plus a fingerprint of ids and paths, and an interrupted build
  resumes; query vectors are cached by text hash. `candidates(texts, k)` returns `Candidate(id, path, score)`
  lists by cosine similarity.
- `cut(tree, top1, level, min_votes, include) -> Cut`: votes of the top-1 candidate per text for its branch at
  `level`; branches with at least `min_votes` stay, `include` (ids or paths) adds more. **Values are every
  node inside the kept branches, without their ancestors**: an answer above a branch root is not in the cut,
  so it goes to review instead of passing as a vague category. `Cut` keeps `branches`, `votes`, `included`,
  `above_level` (texts whose top-1 is above `level` and voted for nothing) and `nodes`.
- `check(tree, value, cut=None) -> Lookup`: `in_cut`, `in_tree` (a valid node outside the cut) or `unknown`,
  with the resolved node (`id`, `path`).

Defaults (`level=2`, `min_votes=2`, `mxbai-embed-large`) are the measured ones: on 100 products of
an open price list (UCI 837), labelled with AI help, the cut kept every reference node.

## Tests

`tests/trees/` imports only this package. The Ollama fork is tested against a stand-in HTTP server on
127.0.0.1; `CONNECTOR_KIT_LIVE=1 uv run pytest -m live` also calls a real local Ollama.
