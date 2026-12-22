"""consensus: every verdict state, the order they are checked in, and what a verdict carries."""

from __future__ import annotations

import pytest

from connector_kit.capabilities.consensus import decide, same
from connector_kit.core import Answer, Answers, Flag, VerdictState

F = "category"


def src(name: str, **answers) -> Answers:
    items = []
    for rid, said in answers.items():
        value, flags = said if isinstance(said, tuple) and len(said) == 2 and isinstance(said[1], tuple) else (said, ())
        items.append(Answer(rid, F, value, flags))
    return Answers(name, tuple(items))


OTHER = ("Other", (Flag.OTHER,))


@pytest.mark.parametrize(
    ("a", "b", "state"),
    [
        ("Home > Mugs", "Home > Mugs", VerdictState.AGREE),
        ("Home > Mugs", "home >  mugs ", VerdictState.AGREE),
        ("Home > Mugs", "Home > Cups", VerdictState.DISAGREE),
        (OTHER, OTHER, VerdictState.OTHER_ALL),
        (OTHER, "Home > Mugs", VerdictState.OTHER_ONE),
        ("Home > Mugs", OTHER, VerdictState.OTHER_ONE),
        (("Mugs", (Flag.NOT_IN_LIST,)), "Home > Mugs", VerdictState.INVALID),
        (("Home > Mugs", (Flag.NOT_IN_LIST,)), ("Home > Mugs", (Flag.NOT_IN_LIST,)), VerdictState.INVALID),
        (("Home > Mugs", (Flag.MODEL_FLAG,)), "Home > Mugs", VerdictState.INVALID),
        (None, "Home > Mugs", VerdictState.INVALID),
        ("  ", "Home > Mugs", VerdictState.INVALID),
        (OTHER, ("x", (Flag.INVALID,)), VerdictState.INVALID),  # a broken answer outranks one escape
    ],
)
def test_states(a, b, state: VerdictState) -> None:
    (v,) = decide([src("luna", p=a), src("sol", p=b)], F, ["p"])
    assert v.state is state
    assert v.record_id == "p" and v.field == F


def test_missing_answer_is_invalid_and_shown_as_none() -> None:
    (v,) = decide([src("luna", p="Home > Mugs"), src("sol")], F, ["p"])
    assert v.state is VerdictState.INVALID
    assert v.by_source == {"luna": "Home > Mugs", "sol": None}
    assert v.chosen is None


def test_one_source_missing_while_the_other_escaped_is_invalid() -> None:
    (v,) = decide([src("luna", p=OTHER), src("sol")], F, ["p"])
    assert v.state is VerdictState.INVALID


def test_agree_chooses_the_first_sources_spelling_and_keeps_all() -> None:
    (v,) = decide([src("luna", p="Home > Mugs"), src("sol", p="home > mugs")], F, ["p"])
    assert v.chosen == "Home > Mugs"
    assert v.by_source == {"luna": "Home > Mugs", "sol": "home > mugs"}


def test_only_agree_carries_a_choice() -> None:
    verdicts = decide([src("luna", a="X", b=OTHER), src("sol", a="Y", b="X")], F, ["a", "b"])
    assert [v.chosen for v in verdicts] == [None, None]


def test_order_follows_record_ids_and_other_fields_are_ignored() -> None:
    luna = Answers("luna", (Answer("b", F, "X"), Answer("a", F, "Y"), Answer("a", "type", "Mug")))
    sol = Answers("sol", (Answer("a", F, "Y"), Answer("b", F, "X")))
    assert [(v.record_id, v.state) for v in decide([luna, sol], F, ["a", "b"])] == [
        ("a", VerdictState.AGREE),
        ("b", VerdictState.AGREE),
    ]


def test_three_sources() -> None:
    sources = [src("a", p="X", q="X"), src("b", p="X", q="X"), src("c", p="X", q="Y")]
    assert [v.state for v in decide(sources, F, ["p", "q"])] == [VerdictState.AGREE, VerdictState.DISAGREE]


def test_lists_compare_as_sets() -> None:
    (v,) = decide([src("a", p=("wool", "Hat")), src("b", p=("hat", "wool"))], F, ["p"])
    assert v.state is VerdictState.AGREE
    assert not same(("wool",), ("wool", "hat"))
    assert same(None, None) and not same(None, "")


def test_sources_must_be_given_once() -> None:
    with pytest.raises(ValueError, match="at least one"):
        decide([], F, ["p"])
    with pytest.raises(ValueError, match="repeated: luna"):
        decide([src("luna"), src("luna")], F, ["p"])
