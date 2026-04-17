"""Tests of the conversion table: entries, lookup, and inheritance."""

from __future__ import annotations

import enum
from typing import Any

import pytest

from eazyrest import FieldConversionError, JSONObject, json_object


def test_enum_members_are_not_read_across_booleans_and_numbers() -> None:
    """JSON true is not the member whose value is 1, nor 1 the member true.

    Python finds them equal, but the schema, which lists the members'
    values, does not.
    """

    class Level(enum.IntEnum):
        LOW = 1

    class Flag(enum.Enum):
        ON = True

    for cls, value in ((Level, True), (Flag, 1)):
        model: Any = json_object(
            type(
                "Holder",
                (JSONObject,),
                {"__annotations__": {"id": int, "v": cls}},
            )
        )
        with pytest.raises(FieldConversionError, match="not a valid"):
            _ = model(json={"id": 1, "v": value}).v

    level: Any = json_object(
        type(
            "Holder",
            (JSONObject,),
            {"__annotations__": {"id": int, "v": Level}},
        )
    )
    assert level(json={"id": 1, "v": 1}).v is Level.LOW
