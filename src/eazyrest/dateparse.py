"""Date and duration parsing helpers used by eazyrest."""

import datetime
import re
from decimal import Decimal
from fractions import Fraction

import dateparser
import dateutil.parser
import isodate
import pytimeparse2
import tzlocal

# A number of seconds, such as "90", "-90", or "1.5".
_SECONDS_RE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")

# The format of str(datetime.timedelta) and Django's duration_string(), for
# example "1 day, 2:03:04", "-1 day, 23:00:00", or "1 02:03:04.000005". Hours
# are optional, so "1:30" is one minute and thirty seconds, as in Django.
# Minutes after hours, and seconds, are less than 60, as both formats write
# them.
_CLOCK_RE = re.compile(
    r"(?:(?P<days>-?[0-9]+) (?:days?, )?)?"
    r"(?:(?P<hours>[0-9]+):(?=[0-5][0-9]:))?"
    r"(?P<minutes>[0-9]+):(?P<seconds>[0-5][0-9])"
    r"(?:\.(?P<microseconds>[0-9]{1,6}))?"
)

_MICROSECONDS_PER_SECOND = 1_000_000


def parse_datetime(
    date: str,
    use_dateparser: bool = True,
    tzinfo: datetime.tzinfo | None = None,
) -> datetime.datetime:
    """Parse a date/time string.

    Args:
        date: Date/time string to parse.
        use_dateparser: If ``True``, parse with ``dateparser``. Otherwise, use
            ``dateutil.parser.parse``.
        tzinfo: Time zone to apply when the parsed datetime is naive. If
            omitted, the local time zone is used.

    Returns:
        Parsed timezone-aware ``datetime``.

    Raises:
        dateutil.parser.ParserError: If parsing fails.
    """
    if use_dateparser:
        dt = dateparser.parse(date)
        if dt is None:
            raise dateutil.parser.ParserError(f"Could not parse '{date}'")
    else:
        # The default supplies the fields that the string omits. It is naive,
        # because the time zone is applied below.
        dt = dateutil.parser.parse(date, default=datetime.datetime.now())  # noqa: DTZ005

    if dt.tzinfo is None:
        if tzinfo is None:
            tzinfo = tzlocal.get_localzone()

        dt = dt.replace(tzinfo=tzlocal.get_localzone())

    return dt


def parse_duration(delta: str | float) -> datetime.timedelta:
    """Parse a duration.

    A number, or a string that holds only a number, is a number of seconds.
    Other strings may have one of these forms:

    - The format of ``str(datetime.timedelta)`` and Django's
      ``duration_string()``, such as ``"1 day, 2:03:04"`` or ``"1 02:03:04"``,
      or minutes and seconds, such as ``"1:30"``.
    - Any other string goes to ``pytimeparse2`` and then to ``isodate``.

    Decimal seconds strings are rounded to the nearest microsecond, with ties
    rounded to even.

    A day is 24 hours, as in ``datetime.timedelta``.

    Args:
        delta: Duration to parse.

    Returns:
        Parsed ``timedelta``.

    Raises:
        TypeError: If ``delta`` is not a string or a number. As for every
            error, the message does not quote ``delta``, which a server or a
            user may have sent.
        ValueError: If ``delta`` is not in a supported form, has surrounding
            whitespace, or is out of the range of ``timedelta``.
    """
    if isinstance(delta, bool) or not isinstance(delta, (str, int, float)):
        raise TypeError(
            "Duration must be a string or a number, "
            f"not {type(delta).__name__}"
        )

    try:
        return _parse_duration(delta)
    except OverflowError as err:
        # timedelta limits the magnitude of each component, so report an
        # oversized duration as an invalid value like a malformed string.
        raise ValueError("Duration is out of range") from err


def _parse_duration(delta: str | float) -> datetime.timedelta:
    """Parse a duration that ``parse_duration()`` has type-checked.

    Args:
        delta: Duration string or number of seconds.

    Returns:
        Parsed ``timedelta``.

    Raises:
        OverflowError: If the duration is out of the range of ``timedelta``.
        ValueError: If ``delta`` is not in a supported form or has surrounding
            whitespace.
    """
    if not isinstance(delta, str):
        return datetime.timedelta(seconds=delta)

    # A date, a time, a decimal, and a key refuse surrounding whitespace, and
    # so does a duration, whichever form it has.
    if delta != delta.strip():
        raise ValueError("Duration has surrounding whitespace")
    text = delta
    if _SECONDS_RE.fullmatch(text):
        microseconds = Fraction(Decimal(text)) * _MICROSECONDS_PER_SECOND
        return datetime.timedelta(microseconds=round(microseconds))

    match = _CLOCK_RE.fullmatch(text)
    if match is not None:
        # Only the days carry a sign, so "-1 day, 23:00:00" is -1 hour.
        return datetime.timedelta(
            days=int(match["days"] or 0),
            hours=int(match["hours"] or 0),
            minutes=int(match["minutes"]),
            seconds=int(match["seconds"]),
            microseconds=int((match["microseconds"] or "").ljust(6, "0")),
        )

    pytimeparse2.disable_dateutil()

    timedelta = pytimeparse2.parse(delta, as_timedelta=True)
    if timedelta is not None:
        assert isinstance(timedelta, datetime.timedelta)
        return timedelta

    # isodate is untyped. It returns an isodate.Duration, which is not a
    # timedelta, for a duration with years or months.
    duration: datetime.timedelta = isodate.parse_duration(delta)
    return duration
