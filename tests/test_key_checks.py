"""Tests of the checks that a primary key goes through."""

from __future__ import annotations

import decimal
import enum
import pathlib
import uuid
from typing import Annotated, Any, Literal, NewType

import pytest

from eazyrest import API, Conversion, JSONObject, json_object


class KeyBase(JSONObject):
    """Models served by the mocked API."""


KeyBase.register_api(API("https://keys.example/"))


def _declare_key(key_type: Any, **extra: Any) -> Any:
    """Decorate a model whose key has a type, and return the model."""
    namespace = {
        "__annotations__": {"id": key_type},
        "class_url": "/things/",
        **extra,
    }
    return json_object(type("Thing", (KeyBase,), namespace))


class Color(enum.Enum):
    """Enum that keys a model."""

    RED = "red"


Serial = NewType("Serial", int)


class Slug(str):
    """Subclass of ``str``."""


class Code(int):
    """Subclass of ``int``."""


@pytest.mark.parametrize(
    "key_type",
    [
        pytest.param(complex, id="complex"),
        pytest.param(pathlib.Path, id="path"),
        pytest.param(bytes, id="bytes"),
        pytest.param(bytes | None, id="optional-bytes"),
        pytest.param(object, id="object"),
        pytest.param(Any, id="any"),
    ],
)
def test_a_key_class_that_nothing_converts_is_refused(key_type: Any) -> None:
    """A class that is neither listed nor converted cannot be a key."""
    with pytest.raises(
        TypeError,
        match=r"Thing\.id is the primary key, whose type must be the one",
    ):
        _declare_key(key_type)


@pytest.mark.parametrize("key_type", [None, type(None)])
def test_a_key_annotated_as_none_is_refused(key_type: Any) -> None:
    """A key whose annotation is None names no type to convert."""
    with pytest.raises(TypeError, match=r"Thing\.id: its annotation is None"):
        _declare_key(key_type)


@pytest.mark.parametrize(
    "key_type",
    [
        int,
        str,
        uuid.UUID,
        Serial,
        Annotated[int | None, "note"],
        str | None,
    ],
)
def test_a_listed_key_class_decorates(key_type: Any) -> None:
    """The classes that the guide lists as keys decorate."""
    _declare_key(key_type)


class MixedKeys(enum.Enum):
    """Enum whose members' values are a string and an integer of one text."""

    TEXT = "1"
    NUMBER = 1


@pytest.mark.parametrize(
    "key_type",
    [
        decimal.Decimal,
        Color,
        MixedKeys | None,
        Literal["a", "b"],
        Literal["1", 1],
        Literal[1, 2] | None,
    ],
)
def test_a_key_of_a_converted_type_or_a_literal_is_refused(
    key_type: Any,
) -> None:
    """A type that eazyrest converts, or a ``Literal``, is no key type.

    The message names the types that a key may be.
    """
    with pytest.raises(
        TypeError, match=r"Thing\.id is the primary key.*a str, an int, or a"
    ):
        _declare_key(key_type)


@pytest.mark.parametrize(
    "key_type",
    [bytes, pathlib.Path, complex, Serial, uuid.UUID, Slug],
)
def test_a_key_class_that_a_conversion_of_the_model_converts_is_refused(
    key_type: Any,
) -> None:
    """A conversion that the model declares for the key's type refuses it.

    That holds for a ``NewType`` of ``int`` and for ``UUID``, which the model's
    conversion replaces, since a conversion may map two of the service's keys
    to one value.
    """
    conversions = {
        key_type: Conversion(
            decode=lambda value, _: value,
            encode=lambda value, _: str(value),
        )
    }

    with pytest.raises(TypeError, match=r"Thing\.id is the primary key"):
        _declare_key(key_type, conversions=conversions)


@pytest.mark.parametrize("key_type", [str | bytes, bytes | str])
def test_a_key_that_is_a_union_with_bytes_is_refused(key_type: Any) -> None:
    """A union of two classes is not one value."""
    with pytest.raises(TypeError, match=r"Thing\.id is the primary key"):
        _declare_key(key_type)


@pytest.mark.parametrize("key_type", [Slug, Code, Slug | None])
def test_a_key_of_a_str_or_int_subclass_is_refused_with_its_remedy(
    key_type: Any,
) -> None:
    """A subclass reads back as a plain str or int, so it is no key."""
    with pytest.raises(TypeError, match=r"Thing\.id.*NewType.*conversion"):
        _declare_key(key_type)


@pytest.mark.parametrize(
    "key_type", [NewType("Handle", str), NewType("Number", int)]
)
def test_a_new_type_of_str_or_int_is_a_key(key_type: Any) -> None:
    """A NewType is the way to a distinct key type without a conversion."""
    _declare_key(key_type)
