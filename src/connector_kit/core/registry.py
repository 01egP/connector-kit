"""Registries with planned parts registered as stubs.

A planned part is known by name and fails fast with the version it arrives in, so the frame is whole
from the start and `connector-kit scenarios` never claims more than the code does.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

from connector_kit.core.errors import ConfigError, NotYetAvailable

T = TypeVar("T")

LATER = "a later version"
"""Version label for planned parts that have no version assigned yet."""


@dataclass(frozen=True)
class Entry:
    name: str
    ready: bool
    version: str | None
    description: str


class Registry(Generic[T]):
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._ready: dict[str, T] = {}
        self._planned: dict[str, tuple[str, str]] = {}
        self._descriptions: dict[str, str] = {}

    def register(self, name: str, obj: T, description: str = "") -> None:
        self._planned.pop(name, None)
        self._ready[name] = obj
        if description or name not in self._descriptions:
            self._descriptions[name] = description

    def register_planned(self, name: str, version: str, description: str = "") -> None:
        if name in self._ready:
            raise ValueError(f"{self.kind} '{name}' is already available")
        self._planned[name] = (version, description)
        self._descriptions[name] = description

    def unregister(self, name: str) -> None:
        self._ready.pop(name, None)
        self._planned.pop(name, None)
        self._descriptions.pop(name, None)

    def get(self, name: str) -> T:
        if name in self._ready:
            return self._ready[name]
        if name in self._planned:
            raise NotYetAvailable(f"{self.kind} '{name}'", self._planned[name][0])
        known = ", ".join(sorted(self.names())) or "none"
        raise ConfigError(f"unknown {self.kind} '{name}'. Known: {known}")

    def knows(self, name: str) -> bool:
        return name in self._ready or name in self._planned

    def is_ready(self, name: str) -> bool:
        return name in self._ready

    def planned_version(self, name: str) -> str | None:
        return self._planned[name][0] if name in self._planned else None

    def names(self) -> list[str]:
        return [*self._ready, *self._planned]

    def entries(self) -> Iterator[Entry]:
        for name in sorted(self.names()):
            if name in self._ready:
                yield Entry(name, True, None, self._descriptions.get(name, ""))
            else:
                version, description = self._planned[name]
                yield Entry(name, False, version, description)


FORMATS: Registry[object] = Registry("format")
ENRICHERS: Registry[object] = Registry("enricher")
EMBEDDERS: Registry[object] = Registry("embedder")
CAPABILITIES: Registry[object] = Registry("capability")
SCENARIOS: Registry[object] = Registry("scenario")

ALL: dict[str, Registry[object]] = {
    "scenarios": SCENARIOS,
    "capabilities": CAPABILITIES,
    "formats": FORMATS,
    "enrichers": ENRICHERS,
    "embedders": EMBEDDERS,
}
