"""Tests of ``TypedDict`` and ``dict[str, T]`` fields."""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Mapping
from typing import (
    Annotated,
    Any,
    NotRequired,
    Required,
)

import pytest
from typing_extensions import ReadOnly, TypedDict

from eazyrest._models import (
    BaseType,
    CollectionType,
    MappingType,
    OptionalType,
    TypedDictType,
    analyze_type,
)


class Window(TypedDict):
    """Time window with a key that may be missing and one that is read-only."""

    start: datetime.datetime
    length: datetime.timedelta
    note: NotRequired[str]
    token: ReadOnly[uuid.UUID]
    day: Required[datetime.date]


class Unresolved(TypedDict):
    """Mapping whose annotation names nothing."""

    missing: Nowhere  # type: ignore[name-defined]  # noqa: F821


@pytest.mark.parametrize(
    ("ty", "expected"),
    [
        (Window, TypedDictType(Window)),
        (Window | None, OptionalType(TypedDictType(Window))),
        (list[Window], CollectionType(list, TypedDictType(Window))),
        (dict[str, int], MappingType(BaseType(int))),
        (Mapping[str, Window], MappingType(TypedDictType(Window))),
        (dict[Any, str], MappingType(BaseType(str))),
        (dict[str, Any], MappingType(BaseType(Any))),
        (dict, BaseType(dict)),
        (tuple[int, ...], CollectionType(tuple, BaseType(int))),
    ],
)
def test_typed_dicts_and_mappings_analyze_as_structure(
    ty: Any, expected: Any
) -> None:
    """A ``TypedDict`` and a mapping with string keys convert their values.

    Args:
        ty: Field annotation.
        expected: Its analyzed type.
    """
    assert analyze_type(ty) == expected


def test_typed_dict_keys_are_analyzed_without_qualifiers() -> None:
    """``Required``, ``NotRequired``, and ``ReadOnly`` do not affect keys."""
    assert TypedDictType(Window).keys == {
        "start": BaseType(datetime.datetime),
        "length": BaseType(datetime.timedelta),
        "note": BaseType(str),
        "token": BaseType(uuid.UUID),
        "day": BaseType(datetime.date),
    }


class Qualified(TypedDict):
    """Keys whose qualifier is inside ``Annotated``, and outside it."""

    outside: NotRequired[Annotated[datetime.date, "text"]]
    inside: Annotated[NotRequired[datetime.date], "text"]
    nested: Annotated[ReadOnly[Required[datetime.date]], "a", "b"]


def test_typed_dict_key_qualifier_is_removed_inside_annotated() -> None:
    """A qualifier inside ``Annotated`` is removed as one outside it is."""
    date = BaseType(datetime.date)
    assert TypedDictType(Qualified).keys == {
        "outside": date,
        "inside": date,
        "nested": date,
    }


def test_a_typed_dict_key_naming_nothing_reports_the_annotations() -> None:
    """The error names the class and carries the undefined name."""
    analyzed = analyze_type(Unresolved)
    assert isinstance(analyzed, TypedDictType)

    with pytest.raises(
        TypeError,
        match=(
            r"^The annotations of Unresolved cannot be resolved: "
            r"name 'Nowhere' is not defined$"
        ),
    ):
        _ = analyzed.keys
