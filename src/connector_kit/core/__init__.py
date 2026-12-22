"""The shared language: types, sockets, registries, errors. Imports nothing else from the package."""

from connector_kit.core.errors import ConfigError, ConnectorKitError, NotYetAvailable, RunError
from connector_kit.core.recipe import Recipe, Step, StepContext
from connector_kit.core.registry import (
    CAPABILITIES,
    EMBEDDERS,
    ENRICHERS,
    FORMATS,
    LATER,
    SCENARIOS,
    Registry,
)
from connector_kit.core.report import RunReport, StepResult, StepRun
from connector_kit.core.sockets import Enricher, Reader, Writer
from connector_kit.core.spec import ConnectorSpec, SpecPath, Strict
from connector_kit.core.types import (
    Answer,
    Answers,
    AnswerValue,
    FieldRequest,
    Flag,
    LastRun,
    Record,
    Records,
    ReviewItem,
    RunMode,
    Table,
    Usage,
    ValueList,
    Verdict,
    VerdictState,
)

__all__ = [
    "CAPABILITIES",
    "EMBEDDERS",
    "ENRICHERS",
    "FORMATS",
    "LATER",
    "SCENARIOS",
    "Answer",
    "AnswerValue",
    "Answers",
    "ConfigError",
    "ConnectorKitError",
    "ConnectorSpec",
    "Enricher",
    "FieldRequest",
    "Flag",
    "LastRun",
    "NotYetAvailable",
    "Reader",
    "Recipe",
    "Record",
    "Records",
    "Registry",
    "ReviewItem",
    "RunError",
    "RunMode",
    "RunReport",
    "SpecPath",
    "Step",
    "StepContext",
    "StepResult",
    "StepRun",
    "Strict",
    "Table",
    "Usage",
    "ValueList",
    "Verdict",
    "VerdictState",
    "Writer",
]
