"""Tests of the refusal of a field type that eazyrest cannot convert."""

from __future__ import annotations

import collections
import datetime
import sys
import typing
from collections.abc import KeysView
from typing import Any

import pytest

from eazyrest import API, FieldConversionError, JSONObject, json_object

BASE = "https://structures.example.com/"


class StructureBase(JSONObject):
    """Base model of these tests."""


StructureBase.register_api(API(BASE))


@pytest.mark.parametrize(
    "annotation",
    [
        collections.Counter[str],
        collections.OrderedDict[str, datetime.date],
        KeysView[str],
    ],
)
def test_types_that_cannot_convert_are_refused(annotation: Any) -> None:
    """A parameterized type that eazyrest does not convert is refused.

    The class is refused when it is decorated, and the message names the field.
    Its items would otherwise pass through unconverted.

    Args:
        annotation: The field's annotation.
    """
    namespace = {
        "__annotations__": {"id": int, "value": annotation},
        "class_url": "/refused/",
        "__module__": __name__,
    }

    with pytest.raises(TypeError) as refused:
        json_object(type("Refused", (StructureBase,), namespace))

    assert not isinstance(refused.value, FieldConversionError)
    assert str(refused.value).startswith("Refused.value: ")


def test_a_field_that_cannot_convert_is_refused_naming_the_field() -> None:
    """A ``Counter[str]`` field raises ``TypeError`` when it is decorated.

    The message names the model and the field, and the reason is the cause.
    """
    with pytest.raises(TypeError, match=r"^Tally\.counts: ") as refused:

        @json_object
        class Tally(StructureBase):
            class_url = "/tallies/"

            id: int
            counts: collections.Counter[str]

    assert not isinstance(refused.value, FieldConversionError)
    assert isinstance(refused.value.__cause__, TypeError)


@pytest.mark.skipif(
    sys.version_info < (3, 12), reason="The type statement needs Python 3.12"
)
def test_a_type_alias_naming_a_class_defined_later_is_decorated() -> None:
    """A type alias whose value is not evaluable yet does not refuse the class.

    The field raises the undefined name when it is first used, and converts
    once the class exists.
    """
    namespace: dict[str, Any] = {}
    exec("type Pending = list[LaterItem]", namespace)  # noqa: S102

    pending: Any = json_object(
        type(
            "Pending",
            (StructureBase,),
            {
                "__annotations__": {"id": int, "items": namespace["Pending"]},
                "class_url": "/pending/",
            },
        )
    )
    obj = pending(json={"id": 1, "items": [1, 2]})
    with pytest.raises(NameError, match="LaterItem"):
        _ = obj.items

    namespace["LaterItem"] = int

    assert obj.items == [1, 2]


@pytest.mark.parametrize(
    "annotation",
    [
        typing.LiteralString,
        typing.Never,
        typing.NoReturn,
        typing.Self,
        typing.Final,
        typing.Literal,
        typing.TypeVar("T"),
        typing.ParamSpec("P"),
        len,
        datetime,
        3,
    ],
    ids=repr,
)
def test_an_annotation_that_is_not_a_type_is_refused_when_decorated(
    annotation: Any,
) -> None:
    """A special form, a type variable, or a value as a field type raises.

    Its JSON would otherwise pass through as it is. The message names the
    field.

    Args:
        annotation: The field's annotation.
    """
    namespace = {
        "__annotations__": {"id": int, "value": annotation},
        "class_url": "/refused/",
        "__module__": __name__,
    }

    with pytest.raises(TypeError, match=r"^Refused\.value: .*not a type"):
        json_object(type("Refused", (StructureBase,), namespace))
