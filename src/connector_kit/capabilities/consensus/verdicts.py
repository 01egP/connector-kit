"""One verdict per record from N sources' answers on one field.

States, checked in this order:

- `other_all`: every source answered the escape value (flag `other`);
- `invalid`: some source has no answer, an empty one, or one flagged anything but `other`
  (`not_in_list`, `invalid`, `model_flag`);
- `other_one`: some sources, not all, answered the escape value;
- `agree`: all values are the same (case, outer and repeated spaces ignored; lists as sets);
- `disagree`: the rest.

Only `agree` carries a `chosen` value (the first source's spelling). `by_source` keeps every source's value,
None for a source without an answer, so a person can see all of them.
"""

from __future__ import annotations

from collections.abc import Sequence

from connector_kit.core import Answers, AnswerValue, Flag, Verdict, VerdictState


def decide(sources: Sequence[Answers], field: str, record_ids: Sequence[str]) -> tuple[Verdict, ...]:
    """Verdicts for `record_ids`, in that order."""
    if not sources:
        raise ValueError("consensus needs at least one source")
    names = [s.source for s in sources]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise ValueError(f"each source once, repeated: {', '.join(repeated)}")
    indexed = [{a.record_id: a for a in s.items if a.field == field} for s in sources]

    verdicts = []
    for rid in record_ids:
        answers = [ix.get(rid) for ix in indexed]
        by_source: dict[str, AnswerValue] = {
            name: (a.value if a is not None else None) for name, a in zip(names, answers, strict=True)
        }
        others = [a for a in answers if a is not None and Flag.OTHER in a.flags]
        rest = [a for a in answers if a is None or Flag.OTHER not in a.flags]
        chosen: AnswerValue = None
        if not rest:
            state = VerdictState.OTHER_ALL
        elif any(a is None or a.flags or _empty(a.value) for a in rest):
            state = VerdictState.INVALID
        elif others:
            state = VerdictState.OTHER_ONE
        else:
            values = [a.value for a in rest if a is not None]  # every one is there and clean by now
            if all(same(v, values[0]) for v in values):
                state, chosen = VerdictState.AGREE, values[0]
            else:
                state = VerdictState.DISAGREE
        verdicts.append(Verdict(rid, field, state, chosen, by_source))
    return tuple(verdicts)


def same(a: AnswerValue, b: AnswerValue) -> bool:
    """Two values mean the same: case, outer and repeated spaces ignored; lists compared as sets."""
    return _key(a) == _key(b)


def _key(value: AnswerValue) -> object:
    if value is None:
        return None
    if isinstance(value, tuple):
        return frozenset(_text(v) for v in value)
    return _text(value)


def _text(value: str) -> str:
    return " ".join(value.split()).casefold()


def _empty(value: AnswerValue) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value == ()
