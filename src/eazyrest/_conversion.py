"""Conversions between Python values and their JSON forms.

A conversion describes one Python type's JSON form: how to read the type
from JSON, and how to write it. The default table holds eazyrest's
conversions for ``datetime``, ``timedelta``, and enums. JSON scalars need
none.
"""

from __future__ import annotations

import datetime
import enum
import math
import sys
from collections.abc import Callable, Iterable, Mapping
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


def _names_member_value(member_value: Any, value: Any) -> bool:
    """Return whether a JSON value is a member's value.

    Args:
        member_value: The JSON value of a member.
        value: JSON value read.

    Returns:
        Whether the two are equal, where a boolean equals no number, although
        Python finds them equal.
    """
    return member_value == value and isinstance(member_value, bool) == (
        isinstance(value, bool)
    )


def _decode_enum(cls: type[enum.Enum], value: Any) -> enum.Enum:
    """Read a member, keeping JSON booleans distinct from numbers."""
    try:
        member = cls(value)
    except ValueError as err:
        if repr(value) in str(err):
            raise ValueError(f"Value is not a valid {cls.__name__}") from err
        raise
    if not isinstance(member, cls) or (
        member.value == value and not _names_member_value(member.value, value)
    ):
        raise ValueError(f"Value is not a valid {cls.__name__}")
    return member


def _decode_enum_value(value: Any, cls: type[Any]) -> enum.Enum:
    """Decode a JSON value as a member of the declared enum.

    Args:
        value: Value of a member of ``cls``.
        cls: The field's enum type.

    Returns:
        The member of ``cls`` whose value is ``value``.
    """
    return _decode_enum(cls, value)


def _encode_enum(value: Any, cls: type[Any]) -> Any:
    """Encode an enum member as its value.

    Args:
        value: Member of ``cls``.
        cls: The field's enum type.

    Returns:
        The member's value.
    """
    del cls
    return value.value


def _check_member_values(name: str, values: Iterable[Any]) -> None:
    """Refuse member values that JSON cannot carry."""
    for value in values:
        if isinstance(value, float) and not math.isfinite(value):
            raise TypeError(f"{name} has a float that is not finite")
        if isinstance(value, int):
            try:
                str(int.__index__(value))
            except ValueError as err:
                raise TypeError(
                    f"{name} has an integer of more than "
                    f"{sys.get_int_max_str_digits()} digits"
                ) from err
        elif value is not None and not isinstance(value, (str, float)):
            raise TypeError(
                f"{name} has a value of type {type(value).__name__}, "
                "which is not a JSON scalar"
            )


DEFAULT_CONVERSIONS: Mapping[type[Any], Conversion] = MappingProxyType(
    {
        enum.Enum: Conversion(decode=_decode_enum_value, encode=_encode_enum),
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
    """Find the built-in conversion for a scalar type."""
    if isinstance(ty, type):
        if issubclass(ty, enum.Enum):
            return DEFAULT_CONVERSIONS[enum.Enum]
        return DEFAULT_CONVERSIONS.get(ty)
    return None
