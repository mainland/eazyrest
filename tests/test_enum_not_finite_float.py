"""An enum with a float that is not finite is refused."""

from __future__ import annotations

import enum
import math
import sys
from typing import Any

import pytest

from eazyrest import JSONObject, json_object


class Level(enum.Enum):
    """An enum whose members are floats."""

    LOW = 1.5
    HIGH = 2.5


class Unbounded(enum.Enum):
    """An enum with a member that is infinite."""

    LOW = 1.5
    TOP = math.inf


class Unknown(enum.Enum):
    """An enum with a member that is not a number."""

    NOTHING = math.nan


def declare(annotation: Any) -> Any:
    """Decorate a model with one field of the given annotation."""
    model: Any = type(
        "Gauge",
        (JSONObject,),
        {
            "__annotations__": {"id": int, "reading": annotation},
            "class_url": "/gauges/",
        },
    )
    return json_object(model)


@pytest.mark.parametrize(
    "annotation",
    [
        Unbounded,
        Unknown,
        Unbounded | None,
        list[Unbounded],
    ],
    ids=[
        "inf_enum",
        "nan_enum",
        "optional_enum",
        "list_of_enums",
    ],
)
def test_a_value_that_is_not_finite_is_refused_at_decoration(
    annotation: Any,
) -> None:
    """The error says that the float is not finite."""
    with pytest.raises(TypeError, match="not finite"):
        declare(annotation)


def test_finite_floats_are_admitted() -> None:
    """A finite float is a JSON number."""
    model = declare(Level)
    assert model(json={"id": 1, "reading": 1.5}).reading is Level.LOW


def test_a_tuple_valued_enum_is_refused() -> None:
    """A JSON array cannot stand for a Python tuple member value."""

    class Pair(enum.Enum):
        ONE = (1, 2)

    with pytest.raises(TypeError, match=r"Gauge.reading.*not a JSON scalar"):
        declare(Pair)


def test_an_enum_integer_must_have_a_json_spelling() -> None:
    """The decimal digit limit of the interpreter applies to members."""
    limit = sys.get_int_max_str_digits()
    if limit == 0:
        pytest.skip("Python permits unlimited integer digits")

    class Count(enum.Enum):
        LARGE = 10**limit

    with pytest.raises(TypeError, match="digits"):
        declare(Count)
