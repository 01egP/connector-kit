"""Turn raw values into `Answer`s the same way for every fork: types normalized, flags from the field's rules."""

from __future__ import annotations

from collections.abc import Iterable

from connector_kit.capabilities.models.job import INVALID, NOT_IN_LIST, OTHER, escape_of
from connector_kit.core import Answer, AnswerValue, FieldRequest


def normalize(request: FieldRequest, raw: object) -> AnswerValue:
    """A list field gives a tuple of strings, other fields a string; an empty answer is None."""
    if raw is None:
        return None
    if request.kind == "list":
        items = raw if isinstance(raw, (list, tuple)) else [raw]
        return tuple(str(i) for i in items if str(i).strip())
    text = str(raw)
    return text if text.strip() else None


def answer(request: FieldRequest, record_id: str, raw: object, flags: Iterable[str] = ()) -> Answer:
    """One answer with its flags: the given ones plus what the field's own rules say about the value."""
    value = normalize(request, raw)
    found = list(dict.fromkeys(flags))
    if request.kind == "enum" and isinstance(value, str):
        key = value.strip().casefold()
        if key == escape_of(request).casefold():
            found.append(OTHER)
        elif request.values is not None and key not in {v.casefold() for v in request.values.values}:
            found.append(NOT_IN_LIST)
    if value is None and request.required:
        found.append(INVALID)
    return Answer(record_id, request.name, value, tuple(dict.fromkeys(found)))
