"""A conversion's schema is copied into plain dictionaries and lists once.

A schema that is no mapping is refused when the conversion is made.
"""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import Conversion


def conversion(schema: Any) -> Conversion:
    """Return a conversion of a value that has the given schema."""
    return Conversion(
        decode=lambda value, cls: cls(),
        encode=lambda value, cls: [],
        schema=schema,
    )


@pytest.mark.parametrize(
    "schema", [True, False, "string", 7, None, [{"type": "string"}]]
)
def test_a_schema_that_is_no_mapping_is_refused_when_it_is_made(
    schema: Any,
) -> None:
    """The conversion raises ``TypeError`` that says what is wrong."""
    with pytest.raises(TypeError, match="schema must be a mapping"):
        conversion(schema)
