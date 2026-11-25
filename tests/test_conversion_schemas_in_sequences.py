"""A conversion's schema is hoisted inside a list or a tuple."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar, Literal

import pytest

from eazyrest import Conversion, JSONObject, json_object


class Thing:
    """A value of a conversion."""


def conversion(schema: Any) -> Conversion:
    """Return a conversion of ``Thing`` that has the given schema."""
    return Conversion(
        decode=lambda value, cls: cls(),
        encode=lambda value, cls: None,
        schema=schema,
    )


class Other:
    """A value whose conversion defines the same name differently."""


@pytest.mark.parametrize("mode", ["read", "write"])
def test_definitions_inside_a_tuple_are_renamed_with_their_references(
    mode: Literal["read", "write"],
) -> None:
    """A reference in a tuple follows its definition to its new name."""

    @json_object
    class Holder(JSONObject):
        """A model whose conversions define ``Part`` differently."""

        conversions: ClassVar[Mapping[Any, Conversion]] = {
            Thing: conversion(
                {
                    "anyOf": ({"$ref": "#/$defs/Part"}, {"type": "null"}),
                    "$defs": {"Part": {"type": "integer"}},
                }
            ),
            Other: conversion(
                {
                    "anyOf": ({"$ref": "#/$defs/Part"}, {"type": "null"}),
                    "$defs": {"Part": {"type": "string"}},
                }
            ),
        }
        id: int
        thing: Thing
        other: Other

    schema = Holder.json_schema(mode)
    assert schema["$defs"] == {
        "Part": {"type": "integer"},
        "Part_2": {"type": "string"},
    }
    properties = schema["properties"]
    assert properties["thing"]["anyOf"][0] == {"$ref": "#/$defs/Part"}
    assert properties["other"]["anyOf"][0] == {"$ref": "#/$defs/Part_2"}
