"""Flags and literals of flag members can read different values."""

from __future__ import annotations

import enum
from typing import Any, Literal

import pytest

from eazyrest import FieldConversionError, JSONObject, json_object


class IPerm(enum.IntFlag):
    """An ``IntFlag``, which keeps what no member names."""

    R = 1
    W = 2


class KPerm(enum.Flag, boundary=enum.KEEP):
    """A ``Flag`` that keeps what no member names."""

    R = 1
    W = 2


class CPerm(enum.Flag, boundary=enum.CONFORM):
    """A ``Flag`` that drops the bits that no member names."""

    R = 1
    W = 2


class SPerm(enum.Flag, boundary=enum.STRICT):
    """A ``Flag`` that refuses what no member names."""

    R = 1
    W = 2


class MPerm(enum.Flag, boundary=enum.KEEP):
    """A flag with a ``_missing_()`` of its own."""

    R = 1

    @classmethod
    def _missing_(cls, value: object) -> Any:
        """Read 99 as ``R``."""
        return cls.R if value == 99 else None


class NonePerm(enum.Flag, boundary=enum.KEEP):
    """A flag whose ``_missing_()`` is a ``staticmethod`` that maps nothing."""

    R = 1
    W = 2

    @staticmethod
    def _missing_(value: object) -> Any:
        """Map nothing."""
        return None


class MapPerm(enum.Flag, boundary=enum.KEEP):
    """A flag whose ``_missing_()`` is a ``staticmethod`` that maps 5."""

    R = 1
    W = 2

    @staticmethod
    def _missing_(value: object) -> Any:
        """Read 5 as ``R``."""
        return MapPerm.R if value == 5 else None


@json_object
class Doc(JSONObject):
    """A model with a ``Literal`` of each flag's members, and the flags."""

    class_url = "/docs/"
    id: int
    ipicks: list[Literal[IPerm.R, IPerm.W]]
    kpicks: list[Literal[KPerm.R, KPerm.W]]
    cpick: Literal[CPerm.R]
    spick: Literal[SPerm.R]
    mpick: Literal[MPerm.R]
    nonepick: Literal[NonePerm.R, NonePerm.W]
    mappick: Literal[MapPerm.R, MapPerm.W]
    ifield: list[IPerm]
    kfield: list[KPerm]
    cfield: list[CPerm]
    sfield: list[SPerm]


def _read(field: str, raw: Any) -> Any:
    return getattr(Doc(json={"id": 1, field: raw}), field)


@pytest.mark.parametrize(
    ("field", "flag"), [("ipicks", IPerm), ("kpicks", KPerm)]
)
def test_a_literal_of_flag_members_reads_members_and_other_integers(
    field: str, flag: Any
) -> None:
    """A member's own value is the member, and any other is as it is."""
    read = _read(field, [1, 2, 3, 0, -2, -1, 4, 1.0])
    assert read[:2] == [flag.R, flag.W]
    assert read[0] is flag.R
    assert read[1] is flag.W
    assert read[2:7] == [3, 0, -2, -1, 4]
    assert [type(item) for item in read[2:7]] == [int] * 5
    assert read[7] is flag.R


def test_a_literal_of_a_conforming_flag_reads_what_the_flag_conforms_to() -> (
    None
):
    """``CONFORM`` drops the bit that no member has, so 5 is ``R``."""
    assert _read("cpick", 5) is CPerm.R
    assert _read("cpick", 2) == 2


def test_a_literal_of_a_strict_flag_reads_other_integers_as_they_are() -> None:
    """``STRICT`` refuses 5, which a ``Literal`` does not check."""
    assert _read("spick", 5) == 5
    assert _read("spick", 1) is SPerm.R


def test_a_literal_of_a_flag_with_its_own_missing_still_maps() -> None:
    """Only ``Flag``'s own ``_missing_()`` is skipped."""
    assert _read("mpick", 99) is MPerm.R
    assert _read("mpick", 5) == 5


def test_a_literal_of_a_flag_with_a_static_missing_asks_it() -> None:
    """A ``staticmethod`` is not ``Flag``'s own ``_missing_()``."""
    assert _read("nonepick", 5) == 5
    assert _read("mappick", 5) is MapPerm.R


@pytest.mark.parametrize(
    ("field", "flag"), [("ipicks", IPerm), ("kpicks", KPerm)]
)
def test_a_literal_leaves_default_flag_lookup_out_of_fallback(
    field: str, flag: type[enum.Flag], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unlisted value stays raw without calling the enum constructor."""
    original = enum.EnumType.__call__

    def checked(cls: type[enum.Flag], *args: Any, **kwargs: Any) -> Any:
        assert cls is not flag
        return original(cls, *args, **kwargs)

    monkeypatch.setattr(enum.EnumType, "__call__", checked)
    assert _read(field, [4]) == [4]


@pytest.mark.parametrize(
    ("field", "flag"), [("ifield", IPerm), ("kfield", KPerm)]
)
def test_a_field_reads_a_flag_combination(field: str, flag: Any) -> None:
    """A flag field reads a combination as a member of its declared type."""
    combined = _read(field, [3])[0]
    assert type(combined) is flag
    assert combined == flag.R | flag.W


def test_a_field_observes_the_declared_flag_boundary() -> None:
    """CONFORM drops unnamed bits and STRICT refuses them."""
    assert _read("cfield", [5]) == [CPerm.R]
    with pytest.raises(FieldConversionError):
        _read("sfield", [5])
