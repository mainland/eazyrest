"""Tests of the checks that a primary key goes through."""

from __future__ import annotations

import pathlib
import uuid
from typing import Annotated, Any, NewType

import pytest

from eazyrest import API, JSONObject, json_object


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
