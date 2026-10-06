"""Tests for date and duration parsing helpers."""

from __future__ import annotations

import datetime
from typing import Any, cast

import pytest

from eazyrest.dateparse import parse_duration


def test_parse_duration_returns_timedelta() -> None:
    """Duration parsing should always produce ``datetime.timedelta``."""
    parsed = parse_duration("1h 30m")

    assert parsed == datetime.timedelta(hours=1, minutes=30)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "1 02:03:04",
            datetime.timedelta(days=1, hours=2, minutes=3, seconds=4),
        ),
        ("-1 23:00:00", datetime.timedelta(hours=-1)),
        (
            "02:03:04.000005",
            datetime.timedelta(hours=2, minutes=3, seconds=4, microseconds=5),
        ),
        (
            "02:03:04.5",
            datetime.timedelta(
                hours=2, minutes=3, seconds=4, milliseconds=500
            ),
        ),
        (
            "02:03:04.25",
            datetime.timedelta(
                hours=2, minutes=3, seconds=4, milliseconds=250
            ),
        ),
        ("-1 day, 23:00:00", datetime.timedelta(hours=-1)),
        ("3 days, 0:00:00", datetime.timedelta(days=3)),
        (
            "P1DT2H3M4S",
            datetime.timedelta(days=1, hours=2, minutes=3, seconds=4),
        ),
        ("-PT1H", datetime.timedelta(hours=-1)),
        ("PT0M", datetime.timedelta(0)),
        ("PT1M", datetime.timedelta(minutes=1)),
        ("1:30", datetime.timedelta(minutes=1, seconds=30)),
        ("1:30:00", datetime.timedelta(hours=1, minutes=30)),
        ("90:00", datetime.timedelta(minutes=90)),
        ("P2W", datetime.timedelta(days=14)),
        ("P1D", datetime.timedelta(days=1)),
        ("PT0S", datetime.timedelta(0)),
        ("90", datetime.timedelta(seconds=90)),
        ("-1.5", datetime.timedelta(seconds=-1.5)),
        (90, datetime.timedelta(seconds=90)),
        (1.5, datetime.timedelta(seconds=1.5)),
    ],
)
def test_parse_duration_formats(
    text: str | float, expected: datetime.timedelta
) -> None:
    """Supported duration forms parse to the expected ``timedelta``.

    Args:
        text: Duration string, or number of seconds, to parse.
        expected: Duration that ``text`` should parse to.
    """
    assert parse_duration(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("8640000000.000001", datetime.timedelta(days=100000, microseconds=1)),
        (
            "-8640000000.000001",
            -datetime.timedelta(days=100000, microseconds=1),
        ),
        ("0.0000005", datetime.timedelta(0)),
        ("0.0000015", datetime.timedelta(microseconds=2)),
        ("86399999999999.999999", datetime.timedelta.max),
        ("-86399999913600.0000005", datetime.timedelta.min),
        ("P999999999DT23H59M59.999999S", datetime.timedelta.max),
        ("-P999999999DT0.0000005S", datetime.timedelta.min),
        (
            "PT0.0000000001H0.000000006M0.00000036S",
            datetime.timedelta(microseconds=1),
        ),
    ],
)
def test_decimal_duration_rounds_the_exact_total_once(
    text: str, expected: datetime.timedelta
) -> None:
    """Keep every decimal contribution until the final microsecond rounding."""
    assert parse_duration(text) == expected


@pytest.mark.parametrize(
    "delta",
    [
        datetime.timedelta(0),
        datetime.timedelta(hours=-1),
        datetime.timedelta(days=-3, microseconds=7),
        datetime.timedelta(seconds=1, microseconds=500),
        datetime.timedelta(days=400, hours=5),
    ],
)
def test_parse_duration_inverts_str(delta: datetime.timedelta) -> None:
    """``str(timedelta)`` output parses back to the same duration.

    Args:
        delta: Duration whose ``str()`` output is parsed.
    """
    assert parse_duration(str(delta)) == delta


@pytest.mark.parametrize(
    "delta",
    [
        "99999999999999999999",
        1e20,
        float("inf"),
        "1000000000 days, 0:00:00",
        "P999999999999D",
        "86399999999999.9999995",
        "-86399999913600.0000006",
        "P999999999DT23H59M59.9999995S",
        "-P999999999DT0.0000006S",
    ],
)
def test_parse_duration_rejects_out_of_range_durations(
    delta: str | float,
) -> None:
    """A duration that ``timedelta`` cannot represent is a ``ValueError``.

    Args:
        delta: Duration string, or number of seconds, too large for
            ``timedelta``.
    """
    with pytest.raises(ValueError, match="out of range"):
        parse_duration(delta)


@pytest.mark.parametrize("delta", [None, True, ["1h"]])
def test_parse_duration_rejects_other_types(delta: Any) -> None:
    """Only strings and numbers are durations.

    Args:
        delta: Value that is neither a string nor a number.
    """
    with pytest.raises(TypeError):
        parse_duration(cast(Any, delta))


@pytest.mark.parametrize(
    "text",
    [
        " 1h",
        "1h ",
        " 1h ",
        "\t1h",
        "1h\n",
        "\x1f1h",
        "\u00a01h",
        "1h\u3000",
        " 90",
        "90 ",
        " 1:30",
        "1:30 ",
        " P1D",
        "P1D ",
        " -1h",
        "1h, ",
    ],
)
def test_parse_duration_refuses_surrounding_whitespace(text: str) -> None:
    """A duration with whitespace around it is refused, in every form.

    Args:
        text: Duration written with whitespace before or after it.
    """
    with pytest.raises(ValueError, match="surrounding whitespace"):
        parse_duration(text)


@pytest.mark.parametrize(
    "text", ["1h 30m", "- 1 hour", "1h, 30m", "1 day, 2:03"]
)
def test_parse_duration_keeps_whitespace_inside_a_duration(text: str) -> None:
    """Whitespace between the parts of a duration is still allowed.

    Args:
        text: Duration written with whitespace between its parts.
    """
    assert isinstance(parse_duration(text), datetime.timedelta)
