"""Tests of the refusal of a field type that eazyrest cannot convert."""

from __future__ import annotations

import collections
import datetime
import sys
import typing
from collections.abc import KeysView
from typing import Any, NewType, TypedDict

import pytest

from eazyrest import API, FieldConversionError, JSONObject, json_object
from eazyrest._models import FixedTupleType, analyze_type

BASE = "https://structures.example.com/"


class StructureBase(JSONObject):
    """Base model of these tests."""


StructureBase.register_api(API(BASE))


@json_object
class Owner(StructureBase):
    """Related model."""

    class_url = "/owners/"

    id: int


@pytest.mark.parametrize(
    ("alias", "origin"),
    [
        (typing.List, list),  # noqa: UP006
        (typing.Dict, dict),  # noqa: UP006
        (typing.Tuple, tuple),  # noqa: UP006
        (typing.Set, set),  # noqa: UP006
        (typing.Type, type),  # noqa: UP006
        (typing.Hashable, collections.abc.Hashable),
        (typing.Sequence, collections.abc.Sequence),
    ],
    ids=repr,
)
def test_a_bare_typing_alias_converts_as_its_origin(
    alias: Any, origin: type[Any]
) -> None:
    """``typing.List`` and the other bare aliases read as ``list`` and so on.

    They are not parameterized, so refusing them as a parameterized type, or as
    a mapping with keys that are not strings, names a defect that is not there.

    Args:
        alias: Bare alias from ``typing``.
        origin: The class that it stands for.
    """
    assert analyze_type(alias) == analyze_type(origin)


def test_a_bare_typing_alias_is_a_field_type() -> None:
    """A field typed by ``typing.Dict`` reads its JSON object as it is."""
    namespace = {
        "__annotations__": {"id": int, "value": typing.Dict},  # noqa: UP006
        "class_url": "/bare/",
        "__module__": __name__,
    }
    model: Any = json_object(type("Bare", (StructureBase,), namespace))

    assert model(json={"id": 1, "value": {"a": 1}}).value == {"a": 1}


def test_an_empty_tuple_type_is_still_a_fixed_tuple() -> None:
    """``tuple[()]`` has no arguments but is not a bare alias."""
    assert analyze_type(tuple[()]) == FixedTupleType(())


@pytest.mark.parametrize(
    "annotation",
    [
        tuple[int, Owner],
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


def test_a_field_naming_a_class_defined_later_is_decorated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name that is not defined yet does not refuse the class.

    The field raises the undefined name when it is first used, and converts
    once the class exists.

    Args:
        monkeypatch: Defines the class as a global, after decoration.
    """

    @json_object
    class Entry(StructureBase):
        class_url = "/entries/"

        id: int
        owner: LaterOwner

    entry = Entry(json={"id": 1, "owner": 2})
    with pytest.raises(NameError, match="LaterOwner"):
        _ = entry.owner

    LaterOwner = NewType("LaterOwner", int)

    monkeypatch.setitem(globals(), "LaterOwner", LaterOwner)

    assert entry.owner == 2


class _Counted(TypedDict):
    """A ``TypedDict`` whose member eazyrest does not convert."""

    counts: collections.Counter[str]


def test_a_typed_dict_member_that_cannot_convert_is_refused_when_used() -> (
    None
):
    """A structure's members are analyzed when the field is first used.

    So the class is decorated, and the field raises ``FieldConversionError``.
    """

    @json_object
    class Census(StructureBase):
        class_url = "/censuses/"

        id: int
        counted: _Counted

    census = Census(json={"id": 1, "counted": {"counts": {"a": 1}}})

    with pytest.raises(FieldConversionError, match=r"^Census\.counted: "):
        _ = census.counted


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
