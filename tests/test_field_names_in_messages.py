"""An error names a field as ``Model.field: detail``, once.

A conversion error, an item of a collection inside one, and a refusal of a
declaration all name the field the same way, and a position goes after the name
and never repeats it.
"""

from __future__ import annotations

import datetime
import enum
from typing import Any

import pytest

from eazyrest import FieldConversionError, JSONObject, json_object
from eazyrest._models import _at_position


@json_object
class Thing(JSONObject):
    """A model with collections of dates."""

    id: int
    day: datetime.date
    days: list[datetime.date]
    grid: list[list[datetime.date]]


def _read(field: str, value: Any) -> str:
    thing = Thing(json={"id": 1, field: value})
    with pytest.raises(FieldConversionError) as caught:
        getattr(thing, field)
    return str(caught.value)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("day", 5, "Thing.day: Date values must be strings, got int"),
        (
            "days",
            ["2024-04-01", 5],
            "Thing.days: [1]: Date values must be strings, got int",
        ),
        (
            "grid",
            [["2024-04-01"], ["2024-04-02", 5]],
            "Thing.grid: [1]: [1]: Date values must be strings, got int",
        ),
    ],
)
def test_a_conversion_error_names_its_field_once(
    field: str, value: Any, message: str
) -> None:
    """The position of an item follows the field's name."""
    assert _read(field, value) == message


def test_a_detail_that_begins_with_the_field_name_is_kept() -> None:
    """A detail that starts as the field's name does is kept whole."""
    error = FieldConversionError(Thing, "day", ValueError("Thing.day: x"))
    error.__cause__ = ValueError("Thing.day: x")

    assert str(_at_position(error, 3)) == "Thing.day: [3]: Thing.day: x"


class _Pair(enum.Enum):
    ORIGIN = (0, 0)


def test_a_refusal_of_a_declaration_names_its_field_once() -> None:
    """A failure at decoration leaves the reason in the cause."""
    with pytest.raises(TypeError, match=r"^Holder\.value: ") as caught:
        json_object(
            type(
                "Holder", (JSONObject,), {"__annotations__": {"value": _Pair}}
            )
        )
    assert str(caught.value).count("Holder.value: ") == 1
    assert "Holder.value: " not in str(caught.value.__cause__)


def test_a_deferred_refusal_names_the_model_that_reads_it_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A subclass checks a deferred field against its own conversions."""
    base: Any = json_object(
        type(
            "Base",
            (JSONObject,),
            {
                "__module__": __name__,
                "__annotations__": {"value": "LaterPair"},
            },
        )
    )
    child = type("Child", (base,), {})
    monkeypatch.setitem(globals(), "LaterPair", _Pair)
    obj = child(json={"value": "origin"})
    with pytest.raises(FieldConversionError) as caught:
        _ = obj.value
    assert caught.value.model is child
    assert caught.value.field == "value"
    assert str(caught.value).count("Child.value: ") == 1
    assert "Child.value: " not in str(caught.value.__cause__)
