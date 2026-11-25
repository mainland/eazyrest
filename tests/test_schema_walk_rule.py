"""One walk reads a conversion's schema.

A conversion's schema holds schemas, JSON data, and references. A model's
schema moves the definitions of an embedded schema into its own ``$defs``, and
reads only what a keyword defines to hold a schema as one.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from eazyrest import Conversion, JSONObject, json_object
from eazyrest._models import _hoist_nested_defs


def keep(value: Any, ty: Any) -> Any:
    """Decode or encode a value as it is."""
    return value


def conversion(schema: Any) -> Conversion:
    """Return a conversion whose schema is ``schema``."""
    return Conversion(decode=keep, encode=keep, schema=schema)


def function_conversion(schema: Any) -> Conversion:
    """Return a conversion that makes its schema with a function."""
    return Conversion(
        decode=keep,
        encode=keep,
        schema=lambda ty, mode: json.loads(json.dumps(schema)),
    )


class Thing:
    """A type that a conversion reads."""


def model_schema(schema: Any, make: Any = conversion) -> dict[str, Any]:
    """Return the schema of a model with a field of a type of ``schema``."""

    @json_object
    class Holder(JSONObject):
        """A model with a field that has a conversion's schema."""

        conversions = {Thing: make(schema)}  # noqa: RUF012
        id: int
        thing: Thing

    return Holder.json_schema()


DATA = [
    "const",
    "enum",
    "default",
    "examples",
    "dependentRequired",
    "example",
    "x-extension",
    "discriminatorish",
]
MAKERS = [conversion, function_conversion]


def hoisted(schema: Any) -> tuple[Any, dict[str, Any]]:
    """Move the definitions below a schema's root into shared ones."""
    defs: dict[str, Any] = {}
    return _hoist_nested_defs(schema, defs), defs


@pytest.mark.parametrize("make", MAKERS, ids=lambda f: f.__name__)
@pytest.mark.parametrize("keyword", DATA)
def test_the_value_of_a_data_keyword_is_data(keyword: str, make: Any) -> None:
    """A value that looks like a schema in a data keyword is kept as it is."""
    data = {"member": {"$id": "urn:x", "$defs": {"D": {"type": "null"}}}}
    schema = model_schema({keyword: data}, make)
    assert schema["properties"]["thing"] == {keyword: data}
    assert hoisted({keyword: data}) == ({keyword: data}, {})


@pytest.mark.parametrize("make", MAKERS, ids=lambda f: f.__name__)
@pytest.mark.parametrize(
    "schema",
    [
        {
            "properties": {
                "$ref": {"type": "string"},
                "s": {"type": "string"},
            },
            "dependentRequired": {"$ref": ["s"]},
        },
        {
            "properties": {
                "$id": {"type": "string"},
                "r": {"type": "integer"},
            },
            "dependentRequired": {"$id": ["r"]},
        },
        {"type": "object", "example": {"$id": "doc-1", "title": "First"}},
        {"type": "object", "x-note": {"$ref": "#/$defs/Missing"}},
    ],
    ids=["ref", "id", "example", "extension"],
)
def test_a_property_named_like_a_keyword_in_data_is_data(
    schema: Any, make: Any
) -> None:
    """A name or key in a data keyword, or an unlisted one, is no keyword."""
    assert model_schema(schema, make)["properties"]["thing"] == schema
