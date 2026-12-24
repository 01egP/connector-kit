"""Parameters of the `shopify_enrich` recipe."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from connector_kit.core import ConnectorSpec, SpecPath, Strict


class TaxonomySpec(Strict):
    file: SpecPath
    version: str


class EmbedderSpec(Strict):
    provider: str = "ollama"
    model: str = "mxbai-embed-large"
    url: str = "http://127.0.0.1:11434"


class CutSpec(Strict):
    level: int = Field(default=2, ge=1)
    min_votes: int = Field(default=2, ge=1)
    include: tuple[str, ...] = ()


class ModelSpec(Strict):
    name: str = Field(min_length=1)
    reasoning_effort: str | None = None


class TagsSpec(Strict):
    max_items: int = Field(default=5, ge=1)


class PileorderSpec(Strict):
    chunk_size: int = Field(default=6, ge=1)
    force: bool = False
    """Redo answers made with an earlier job config (a new cut, new rules). Off: pileorder stops and says so."""


class ShopifyEnrichSpec(ConnectorSpec):
    scenario: Literal["shopify_enrich"]  # pyright: ignore[reportIncompatibleVariableOverride]  # the model is frozen
    taxonomy: TaxonomySpec
    embedder: EmbedderSpec = EmbedderSpec()
    cut: CutSpec = CutSpec()
    models: tuple[ModelSpec, ...] = Field(min_length=2)
    prefer: str
    text_columns: tuple[str, ...] = Field(default=("Title", "Vendor", "Description"), min_length=1)
    body_max_words: int = Field(default=60, ge=1)
    labeling_rules: SpecPath | None = None
    overwrite: bool = False
    category_format: Literal["path", "id"] = "path"
    tags: TagsSpec = TagsSpec()
    pileorder: PileorderSpec = PileorderSpec()

    @model_validator(mode="after")
    def _models_and_prefer(self) -> ShopifyEnrichSpec:
        names = [m.name for m in self.models]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"models: each model once, repeated: {', '.join(duplicates)}")
        if self.prefer not in names:
            raise ValueError(f"prefer: '{self.prefer}' is not one of models ({', '.join(names)})")
        return self
