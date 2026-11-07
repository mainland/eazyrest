"""Tests of ``dict[str, T]`` fields."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest._models import (
    BaseType,
    CollectionType,
    MappingType,
    analyze_type,
)


@pytest.mark.parametrize(
    ("ty", "expected"),
    [
        (dict[str, int], MappingType(BaseType(int))),
        (dict[Any, str], MappingType(BaseType(str))),
        (dict[str, Any], MappingType(BaseType(Any))),
        (dict, BaseType(dict)),
        (tuple[int, ...], CollectionType(tuple, BaseType(int))),
    ],
)
def test_typed_dicts_and_mappings_analyze_as_structure(
    ty: Any, expected: Any
) -> None:
    """A mapping with string keys converts its values.

    Args:
        ty: Field annotation.
        expected: Its analyzed type.
    """
    assert analyze_type(ty) == expected
