"""The base of every connector spec: parameters only, frozen, unknown keys rejected.

A recipe declares its own spec by subclassing `ConnectorSpec`. Paths are resolved against the folder
of the spec file (passed as validation context `base_dir`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, ClassVar

from pydantic import AfterValidator, BaseModel, ConfigDict, ValidationInfo


def _resolve(value: Path, info: ValidationInfo) -> Path:
    if value.is_absolute():
        return value
    base = (info.context or {}).get("base_dir")
    return (Path(base) / value).resolve() if base is not None else value.resolve()


SpecPath = Annotated[Path, AfterValidator(_resolve)]
"""A path in a spec, relative to the spec file."""


class Strict(BaseModel):
    """Base for every part of a spec: frozen, unknown keys are errors."""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)


class ConnectorSpec(Strict):
    scenario: str
    input: SpecPath
    output_dir: SpecPath = Path("out")
    work_dir: SpecPath = Path(".connector-kit")

    cache_exempt: ClassVar[frozenset[str]] = frozenset({"output_dir", "work_dir"})
    """Fields that do not change results, so they are left out of the cache key."""
