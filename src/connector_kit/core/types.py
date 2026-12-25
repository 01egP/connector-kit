"""The shared language of capabilities: plain frozen values, nothing about a particular format or domain."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Literal

AnswerValue = str | tuple[str, ...] | None


@dataclass(frozen=True)
class Record:
    """One logical item (a product, an order, a contact) with its fields as text."""

    id: str
    fields: Mapping[str, str]


@dataclass(frozen=True)
class Records:
    """Records in input order, addressable by id. Ids are unique."""

    items: tuple[Record, ...] = ()

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for r in self.items:
            if r.id in seen:
                raise ValueError(f"duplicate record id '{r.id}'")
            seen.add(r.id)

    def __iter__(self) -> Iterator[Record]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def ids(self) -> tuple[str, ...]:
        return tuple(r.id for r in self.items)

    def get(self, record_id: str) -> Record | None:
        for r in self.items:
            if r.id == record_id:
                return r
        return None


@dataclass(frozen=True)
class Table:
    """A file as read: its header and a `Records` view.

    `handle` is opaque to everyone but the format that produced it; it holds what that format needs to
    write the file back unchanged (row layout, quoting, encoding).
    """

    header: tuple[str, ...]
    records: Records
    handle: object = None


@dataclass(frozen=True)
class ValueList:
    """Allowed values for a field, with where they came from (a file, a cut of a tree)."""

    values: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class FieldRequest:
    """One field an enricher is asked to fill."""

    name: str
    kind: Literal["enum", "string", "list"]
    values: ValueList | None = None
    escape: str | None = None
    max_items: int | None = None
    max_words: int | None = None
    pattern: str | None = None
    required: bool = False
    description: str | None = None


class Flag:
    """Flags on an answer. Plain strings, so a fork may add its own; these are the ones every part knows."""

    OTHER = "other"
    """The source answered the escape value: nothing in the list fits."""
    NOT_IN_LIST = "not_in_list"
    """The value is outside the allowed list."""
    INVALID = "invalid"
    """The value breaks another check of the field (empty but required, too long, wrong pattern)."""
    MODEL_FLAG = "model_flag"
    """The source itself marked the answer as doubtful."""

    ALL = (OTHER, NOT_IN_LIST, INVALID, MODEL_FLAG)


@dataclass(frozen=True)
class Answer:
    """One source's answer for one field of one record.

    Flags: `other` (the escape value), `not_in_list`, `invalid`, `model_flag` (the source marked it doubtful).
    """

    record_id: str
    field: str
    value: AnswerValue
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Answers:
    """All answers of one source (one model)."""

    source: str
    items: tuple[Answer, ...] = ()

    def get(self, record_id: str, field_name: str) -> Answer | None:
        for a in self.items:
            if a.record_id == record_id and a.field == field_name:
                return a
        return None


@dataclass(frozen=True)
class LastRun:
    """The latest run of one source on its own: how many records it answered, what that cost, how many failed."""

    records: int
    cost_usd: Decimal | None = None
    failed: int = 0
    """Records sent but left without an answer. A record with no text is never sent, so it is not here."""


@dataclass(frozen=True)
class Usage:
    """Tokens and cost spent by one source, earlier runs included; `last_run` is the latest run alone.

    `cost_usd` is an exact decimal, never a float; None when the source cannot price it ("price unknown", not zero).
    """

    source: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal | None = None
    last_run: LastRun | None = None


class VerdictState(str, Enum):
    AGREE = "agree"
    DISAGREE = "disagree"
    OTHER_ONE = "other_one"
    OTHER_ALL = "other_all"
    INVALID = "invalid"


@dataclass(frozen=True)
class Verdict:
    """The outcome of comparing several sources on one field of one record."""

    record_id: str
    field: str
    state: VerdictState
    chosen: AnswerValue = None
    by_source: Mapping[str, AnswerValue] = dataclasses.field(default_factory=dict)


@dataclass(frozen=True)
class ReviewItem:
    """A field a person has to check: what each source said, what is prefilled, and why it is here."""

    record_id: str
    field: str
    answers: Mapping[str, AnswerValue]
    prefilled: AnswerValue
    reason: str
    hint: str = ""


class RunMode(str, Enum):
    RUN = "run"
    SAMPLE = "sample"
    DRY_RUN = "dry-run"
