"""Tests of the conversion table: entries, lookup, and inheritance."""

from __future__ import annotations

import datetime
import decimal
import enum
import ipaddress
import uuid
from collections.abc import (
    Mapping,
)
from typing import Any, ClassVar

import pytest

from eazyrest import (
    API,
    DEFAULT_CONVERSIONS,
    Conversion,
    FieldConversionError,
    JSONObject,
    json_object,
)

ADDRESS = Conversion(
    decode=lambda value, cls: cls(value),
    encode=lambda value, cls: str(value),
)


class TableBase(JSONObject):
    """Base model whose table converts IPv4 addresses."""

    conversions: ClassVar[Mapping[Any, Conversion]] = {
        ipaddress.IPv4Address: ADDRESS
    }


TableBase.register_api(API("https://table.example.com/"))


@json_object
class Host(TableBase):
    """Model with fields of types that the table converts."""

    class_url = "/hosts/"

    id: int
    address: ipaddress.IPv4Address
    allowed: list[ipaddress.IPv4Address]
    when: datetime.datetime


HOST_JSON: dict[str, Any] = {
    "id": 1,
    "address": "10.0.0.1",
    "allowed": ["10.0.0.2"],
    "when": "2026-01-02T03:04:05Z",
}


def test_table_entries_convert_wherever_their_type_appears() -> None:
    """A class's entry converts its type in fields and lists."""
    host = Host(json=dict(HOST_JSON))

    assert host.address == ipaddress.IPv4Address("10.0.0.1")
    assert host.allowed == [ipaddress.IPv4Address("10.0.0.2")]

    host.allowed = [ipaddress.IPv4Address("10.0.0.6")]
    assert host.json["allowed"] == ["10.0.0.6"]


def test_default_table_is_public_and_read_only() -> None:
    """The default table lists its types, and cannot be changed."""
    assert set(DEFAULT_CONVERSIONS) == {
        datetime.datetime,
        datetime.date,
        datetime.time,
        datetime.timedelta,
        uuid.UUID,
        decimal.Decimal,
        enum.Enum,
    }
    with pytest.raises(TypeError):
        DEFAULT_CONVERSIONS[uuid.UUID] = ADDRESS  # type: ignore[index]


def test_conversion_fields_are_keywords() -> None:
    """``Conversion`` takes no positional arguments, so it can gain fields."""
    with pytest.raises(TypeError, match="positional"):
        Conversion(ADDRESS.decode, ADDRESS.encode)  # type: ignore[call-arg]


def test_enum_members_are_not_read_across_booleans_and_numbers() -> None:
    """JSON true is not the member whose value is 1, nor 1 the member true.

    Python finds them equal, but the schema, which lists the members'
    values, does not.
    """

    class Level(enum.IntEnum):
        LOW = 1

    class Flag(enum.Enum):
        ON = True

    for cls, value in ((Level, True), (Flag, 1)):
        model: Any = json_object(
            type(
                "Holder",
                (JSONObject,),
                {"__annotations__": {"id": int, "v": cls}},
            )
        )
        with pytest.raises(FieldConversionError, match="not a valid"):
            _ = model(json={"id": 1, "v": value}).v

    level: Any = json_object(
        type(
            "Holder",
            (JSONObject,),
            {"__annotations__": {"id": int, "v": Level}},
        )
    )
    assert level(json={"id": 1, "v": 1}).v is Level.LOW
