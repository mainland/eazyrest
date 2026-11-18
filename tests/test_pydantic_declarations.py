"""Tests of declarations that are written for Pydantic."""

import dataclasses
import typing
from collections.abc import Callable
from typing import Any, NamedTuple, TypedDict

import pytest

from eazyrest import (
    API,
    Conversion,
    JSONObject,
    json_object,
)

pytest.importorskip("pydantic")

from pydantic import BaseModel, ConfigDict, RootModel, with_config

BASE = "https://declarations.example.com/"


class Point(BaseModel):
    """Pydantic model."""

    x: int


class Tags(RootModel[list[str]]):
    """Pydantic root model."""


@with_config(ConfigDict(extra="allow"))
class Settings(TypedDict):
    """``TypedDict`` with a Pydantic config."""

    theme: str


@with_config(ConfigDict(extra="forbid"))
@dataclasses.dataclass
class Spot:
    """Dataclass with a Pydantic config."""

    x: int


@with_config(ConfigDict(extra="forbid"))
class Pair(NamedTuple):
    """``NamedTuple`` with a Pydantic config."""

    x: int


class Detail(TypedDict):
    """Plain ``TypedDict`` that is the vehicle for a nested member."""

    inner: Any


# Each class, with a conversion that reads and writes it as JSON.
_CLASSES: dict[str, tuple[Any, Conversion]] = {
    "model": (
        Point,
        Conversion(
            decode=lambda value, cls: cls.model_validate(value),
            encode=lambda value, cls: value.model_dump(),
        ),
    ),
    "root_model": (
        Tags,
        Conversion(
            decode=lambda value, cls: cls(value),
            encode=lambda value, cls: value.root,
        ),
    ),
    "typed_dict": (
        Settings,
        Conversion(
            decode=lambda value, cls: {**value, "read": True},
            encode=lambda value, cls: {
                key: item for key, item in value.items() if key != "read"
            },
        ),
    ),
    "dataclass": (
        Spot,
        Conversion(
            decode=lambda value, cls: cls(**value),
            encode=lambda value, cls: dataclasses.asdict(value),
        ),
    ),
}

_JSON = {
    "model": {"x": 1},
    "root_model": ["a"],
    "typed_dict": {"theme": "dark"},
    "dataclass": {"x": 1},
}


def _in_typed_dict(ty: Any) -> Any:
    """Return a ``TypedDict`` that has a key of a type.

    Args:
        ty: Type of the key.

    Returns:
        The ``TypedDict``.
    """
    return typing.cast(Any, TypedDict)("Holding", {"inner": ty})


def _in_dataclass(ty: Any) -> Any:
    """Return a dataclass that has a field of a type.

    Args:
        ty: Type of the field.

    Returns:
        The dataclass.
    """
    return dataclasses.make_dataclass("Holding", [("inner", ty)])


def _in_named_tuple(ty: Any) -> Any:
    """Return a ``NamedTuple`` that has a field of a type.

    Args:
        ty: Type of the field.

    Returns:
        The ``NamedTuple``.
    """
    return NamedTuple("Holding", [("inner", ty)])


# Where a class appears in a field's annotation, as a function of the class.
_PLACES: dict[str, Callable[[Any], Any]] = {
    "root": lambda ty: ty,
    "optional": lambda ty: ty | None,
    "list": lambda ty: list[ty],  # type: ignore[valid-type]
    "mapping": lambda ty: dict[str, ty],  # type: ignore[valid-type]
    "fixed_tuple": lambda ty: tuple[int, ty],  # type: ignore[valid-type]
    "annotated": lambda ty: typing.Annotated[ty, "metadata"],
    "new_type": lambda ty: typing.NewType("Wrapped", ty),
    "typed_dict": _in_typed_dict,
    "dataclass": _in_dataclass,
    "named_tuple": _in_named_tuple,
}


def _model(hint: Any, conversions: dict[Any, Conversion] | None = None) -> Any:
    """Decorate a model with one field of a type.

    Args:
        hint: Annotation of the field ``value``.
        conversions: The model's conversions, or ``None`` for none.

    Returns:
        The decorated class.

    Raises:
        TypeError: If decorating the class refuses the field.
    """
    body: dict[str, Any] = {
        "__module__": __name__,
        "class_url": "/holders/",
        "__annotations__": {"id": int, "value": hint},
    }
    if conversions is not None:
        body["conversions"] = conversions
    model: Any = json_object(type("Holder", (JSONObject,), body))
    model.register_api(API(BASE))
    return model


@pytest.mark.parametrize("place", ["root", "optional", "list", "dataclass"])
@pytest.mark.parametrize("name", sorted(_CLASSES))
def test_a_class_configured_for_pydantic_is_accepted_with_a_conversion(
    name: str, place: str
) -> None:
    """An entry that owns the class makes the field convert by the entry.

    Args:
        name: Which class.
        place: Where the class appears in the field's annotation.
    """
    cls, conversion = _CLASSES[name]
    model = _model(_PLACES[place](cls), {cls: conversion})
    raw = _JSON[name]
    json = {
        "root": raw,
        "optional": raw,
        "list": [raw],
        "dataclass": {"inner": raw},
    }[place]

    obj = model(json={"id": 1, "value": json})
    value = obj.value

    assert value is not None
    assert obj.json == {"id": 1, "value": json}


class _CountingMeta(type):
    """Metaclass that counts the lookups of Pydantic's config attribute."""

    lookups = 0

    def __getattribute__(cls, name: str) -> Any:
        """Count a lookup of ``__pydantic_config__``, then look it up.

        Args:
            name: Attribute name.

        Returns:
            The attribute.
        """
        if name == "__pydantic_config__":
            count = _CountingMeta.lookups + 1
            type.__setattr__(_CountingMeta, "lookups", count)
        return super().__getattribute__(name)


@dataclasses.dataclass
class _Counted(metaclass=_CountingMeta):
    """Dataclass that counts how often a refusal looks at it."""

    x: int


def test_a_late_member_is_checked_once_and_not_for_each_value() -> None:
    """The check of a member that resolves late does not repeat for a value."""

    @dataclasses.dataclass
    class Waiting:
        inner: "LaterCounted"  # type: ignore[name-defined]  # noqa: F821

    model = _model(list[Waiting])
    items = [{"inner": {"x": index}} for index in range(5)]
    first = model(json={"id": 1, "value": items})
    globals()["LaterCounted"] = _Counted
    try:
        assert len(first.value) == 5
        after_first_use = _CountingMeta.lookups
        assert len(model(json={"id": 2, "value": items}).value) == 5
    finally:
        del globals()["LaterCounted"]

    assert _CountingMeta.lookups == after_first_use


def test_annotated_types_constraints_are_accepted() -> None:
    """Constraints that other libraries use too do not opt in to Pydantic."""
    annotated_types = pytest.importorskip("annotated_types")
    model = _model(typing.Annotated[int, annotated_types.Gt(0)])

    assert model(json={"id": 1, "value": -1}).value == -1
