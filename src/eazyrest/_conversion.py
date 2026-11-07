"""Conversions between Python values and their JSON forms.

A conversion describes one Python type's JSON form: how to read the type
from JSON, and how to write it. The default table holds eazyrest's
conversions for ``datetime`` and ``timedelta``. JSON scalars need
none.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from .dateparse import parse_duration


@dataclass(frozen=True, kw_only=True)
class Conversion:
    """How to read and write one Python type's JSON form.

    Each function receives the value and its declared type.
    """

    decode: Callable[[Any, type[Any]], Any]
    """Read a JSON value, other than ``null``, as a value of the declared
    type. ``null`` reads as ``None`` for every type, without a conversion."""

    encode: Callable[[Any, type[Any]], Any]
    """Write a value of the declared type as JSON. It is called only for
    instances of the declared type, so any other value, such as a string
    assigned to a ``datetime`` field, is written as it is."""


DEFAULT_CONVERSIONS: Mapping[type[Any], Conversion] = MappingProxyType(
    {
        datetime.datetime: Conversion(
            decode=lambda value, _: datetime.datetime.fromtimestamp(
                value, datetime.UTC
            ),
            encode=lambda value, _: value.timestamp(),
        ),
        datetime.timedelta: Conversion(
            decode=lambda value, _: parse_duration(value),
            encode=lambda value, _: str(value),
        ),
    }
)
"""eazyrest's conversions, keyed by the type they convert."""


def _conversion_of(ty: Any) -> Conversion | None:
    """Find the built-in conversion for an exact scalar type."""
    if isinstance(ty, type):
        return DEFAULT_CONVERSIONS.get(ty)
    return None
