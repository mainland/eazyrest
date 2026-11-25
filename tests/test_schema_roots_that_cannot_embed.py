"""A conversion's schema is embedded in a model's."""

from __future__ import annotations

from typing import Any

from eazyrest import Conversion, JSONObject, json_object


class Money:
    """A class of the program that a conversion reads."""


def entry(schema: Any) -> Conversion:
    """Return a conversion with a schema."""
    return Conversion(
        decode=lambda value, cls: Money(),
        encode=lambda value, cls: "1",
        schema=schema,
    )


def declare(conversion: Conversion) -> Any:
    """Decorate a model whose field is converted by ``conversion``."""
    base: Any = type(
        "Base", (JSONObject,), {"conversions": {Money: conversion}}
    )
    model: Any = type(
        "Bill",
        (base,),
        {
            "__annotations__": {"id": int, "total": Money},
            "class_url": "/bills/",
        },
    )
    return json_object(model)


def test_a_defs_that_is_a_mapping_is_embedded() -> None:
    """A mapping of definitions is taken and moved into the model's."""
    schema = {"$defs": {"Part": {"type": "string"}}, "$ref": "#/$defs/Part"}
    model = declare(entry(schema))
    assert "Part" in model.json_schema()["$defs"]
