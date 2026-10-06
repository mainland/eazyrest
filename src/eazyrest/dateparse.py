"""Date and duration parsing helpers used by eazyrest."""

import datetime
import re
from decimal import Decimal
from fractions import Fraction

import dateutil.parser
import isodate

__all__ = ["parse_datetime", "parse_duration"]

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

# An optional sign followed by terms such as "1h", "30 m", or "1.5 hours,".
_SIGN_RE = re.compile(r"(?P<sign>[+-]?)\s*")
# Both cases of the ASCII letters are spelled out, since a case-insensitive
# match also takes U+212A, the Kelvin sign, for "k", and U+017F, the long s,
# for "s". The micro sign and the Greek small mu are in the class on purpose.
_TERM_RE = re.compile(
    r"(?P<number>[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\s*"
    r"(?P<unit>[a-zA-Z\u00b5\u03bc]+)\s*,?\s*"
)

_MICROSECONDS_PER_SECOND = 1_000_000

# Number of microseconds in each unit of a duration term. Go writes
# microseconds with U+00B5 MICRO SIGN and also accepts U+03BC GREEK SMALL MU.
_UNITS = {
    name: microseconds
    for microseconds, names in [
        (604_800 * _MICROSECONDS_PER_SECOND, "w wk wks week weeks"),
        (86_400 * _MICROSECONDS_PER_SECOND, "d day days"),
        (3_600 * _MICROSECONDS_PER_SECOND, "h hr hrs hour hours"),
        (60 * _MICROSECONDS_PER_SECOND, "m min mins minute minutes"),
        (_MICROSECONDS_PER_SECOND, "s sec secs second seconds"),
        (1_000, "ms msec msecs millisecond milliseconds"),
        (1, "us \u00b5s \u03bcs usec usecs microsecond microseconds"),
    ]
    for name in names.split()
}

_ISO_NUMBER = r"[0-9]+(?:[.,][0-9]+)?"
_ISO_RE = re.compile(
    rf"(?P<sign>[+-]?)P(?=[0-9T])"
    rf"(?P<years>{_ISO_NUMBER}Y)?(?P<months>{_ISO_NUMBER}M)?"
    rf"(?P<w>{_ISO_NUMBER}W)?(?P<d>{_ISO_NUMBER}D)?"
    rf"(?:T(?=[0-9])(?P<h>{_ISO_NUMBER}H)?(?P<m>{_ISO_NUMBER}M)?"
    rf"(?P<s>{_ISO_NUMBER}S)?)?"
)

# Units recognized only to reject them, because they have no fixed length.
_CALENDAR_UNITS = frozenset(
    {"y", "yr", "yrs", "year", "years"}
    | {"mo", "mos", "mth", "mths", "month", "months"}
)


def parse_datetime(value: str | float) -> datetime.datetime:
    """Parse a datetime as eazyrest's ``datetime`` fields read it.

    A string is an ISO 8601 datetime or date, such as
    ``"2024-04-01T12:00:00Z"`` or ``"2024-04-01"``. A number is a Unix
    timestamp, in seconds.

    Args:
        value: ISO 8601 string, or number of seconds since the Unix epoch.

    Returns:
        Parsed ``datetime``. A UTC offset becomes a ``datetime.timezone``, and
        a string without one parses to a naive ``datetime``. A timestamp parses
        to an aware UTC ``datetime``.

    Raises:
        TypeError: If ``value`` is neither a string nor a number. As for every
            error, the message does not quote ``value``, which a server or a
            user may have sent.
        ValueError: If a string is not an ISO 8601 datetime, or a timestamp is
            out of the range that ``datetime`` represents.
    """
    if isinstance(value, str):
        try:
            dt = dateutil.parser.isoparse(value)
        except ValueError as err:
            raise ValueError("Datetime is not in ISO 8601 format") from err
        except OverflowError as err:
            # isoparse() reads 24:00 as the next day's midnight, which may be
            # out of range, as for 9999-12-31T24:00:00.
            raise ValueError("Datetime is out of range") from err

        offset = dt.utcoffset()
        if offset is not None:
            # isoparse() returns dateutil time zones. Use the standard
            # library's fixed-offset time zone, as timestamps do.
            dt = dt.replace(tzinfo=datetime.timezone(offset))

        return dt

    if not isinstance(value, bool) and isinstance(value, (int, float)):
        try:
            return datetime.datetime.fromtimestamp(value, datetime.UTC)
        except (OverflowError, OSError, ValueError) as err:
            # The platform's time_t limits the range, so report it as an
            # invalid value like a malformed string.
            raise ValueError("Timestamp is out of range") from err

    raise TypeError(
        "Datetime values must be ISO 8601 strings or Unix timestamps, "
        f"got {type(value).__name__}"
    )


def _calendar_units_error() -> ValueError:
    """Return the error for a duration with years or months.

    Returns:
        ``ValueError`` that says the duration has years or months.
    """
    return ValueError(
        "Duration has years or months, which have no fixed length"
    )


def _parse_terms(text: str) -> datetime.timedelta | None:
    """Parse a duration written as terms with units, such as ``"1h 30m"``.

    Args:
        text: Duration without surrounding whitespace, which the caller has
            refused.

    Returns:
        Parsed ``timedelta``, or ``None`` if ``text`` is not a sequence of
        terms with units.

    Raises:
        ValueError: If a term has an unknown unit, years, or months.
    """
    sign_match = _SIGN_RE.match(text)
    assert sign_match is not None
    pos = sign_match.end()

    total = Fraction(0)
    while pos < len(text):
        match = _TERM_RE.match(text, pos)
        if match is None:
            return None

        unit = match["unit"].lower()
        if unit in _CALENDAR_UNITS:
            raise _calendar_units_error()
        if unit not in _UNITS:
            raise ValueError("Duration has an unknown unit")

        total += Fraction(Decimal(match["number"])) * _UNITS[unit]
        pos = match.end()

    if pos == sign_match.end():
        return None

    # The sign applies to the whole duration, so "-1h30m" is -90 minutes.
    if sign_match["sign"] == "-":
        total = -total
    return datetime.timedelta(microseconds=round(total))


def _parse_iso_duration(text: str) -> datetime.timedelta:
    """Parse the fixed-length components of an ISO 8601 duration.

    Args:
        text: Duration beginning with an optional sign and ``P``.

    Returns:
        Parsed ``timedelta`` rounded once to the nearest microsecond.

    Raises:
        ValueError: If the syntax is invalid or uses years or months.
        OverflowError: If the total is out of range for ``timedelta``.
    """
    match = _ISO_RE.fullmatch(text)
    if match is None:
        # Preserve the calendar-unit error for the alternative ISO duration
        # spelling that uses a date and a time.
        if text.startswith("P"):
            try:
                isodate.parse_datetime(text[1:])
            except ValueError:
                pass
            else:
                raise _calendar_units_error()
        raise ValueError("Duration is not in ISO 8601 format")

    if match["years"] is not None or match["months"] is not None:
        raise _calendar_units_error()

    total = Fraction(0)
    for unit in ("w", "d", "h", "m", "s"):
        component = match[unit]
        if component is not None:
            number = Decimal(component[:-1].replace(",", "."))
            total += Fraction(number) * _UNITS[unit]
    if match["sign"] == "-":
        total = -total
    return datetime.timedelta(microseconds=round(total))


def parse_duration(delta: str | float) -> datetime.timedelta:
    """Parse a duration.

    A number, or a string that holds only a number, is a number of seconds.
    Other strings may have one of these forms:

    - The format of ``str(datetime.timedelta)`` and Django's
      ``duration_string()``, such as ``"1 day, 2:03:04"`` or ``"1 02:03:04"``,
      or minutes and seconds, such as ``"1:30"``.
    - Terms with units, such as ``"1h 30m"``, ``"1.5 hours"``, ``"2 weeks"``,
      or Go's ``"1h30m0s"``. The units are weeks (``w``), days (``d``), hours
      (``h``), minutes (``m``), seconds (``s``), milliseconds (``ms``), and
      microseconds (``us``), also written as words such as ``hours``. A leading
      sign applies to the whole duration.
    - ISO 8601 durations, such as ``"P1DT2H3M4S"`` or ``"-PT1H"``.

    Decimal seconds strings, terms with units, and ISO 8601 durations are
    rounded to the nearest microsecond after summing their contributions, with
    ties rounded to even.

    Durations with years or months are rejected in every form, including zero
    years or months, because those units have no fixed length. A day is 24
    hours, as in ``datetime.timedelta``.

    Args:
        delta: Duration to parse.

    Returns:
        Parsed ``timedelta``.

    Raises:
        TypeError: If ``delta`` is not a string or a number. As for every
            error, the message does not quote ``delta``, which a server or a
            user may have sent.
        ValueError: If ``delta`` is not in a supported form, has surrounding
            whitespace, has an unknown unit, has years or months, or is out of
            the range of ``timedelta``.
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
        ValueError: If ``delta`` is not in a supported form, has surrounding
            whitespace, has an unknown unit, or has years or months.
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

    duration = _parse_terms(text)
    if duration is not None:
        return duration

    if re.fullmatch(r"[+-]?P.*", text):
        return _parse_iso_duration(text)

    raise ValueError("Duration is not in a supported format")
