"""Tests of the checks that a primary key goes through."""

from __future__ import annotations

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
