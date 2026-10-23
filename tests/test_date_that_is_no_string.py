"""A date field says what it got when the JSON is no string."""

from __future__ import annotations

import datetime
from typing import Any

import pytest

from eazyrest import API, FieldConversionError, JSONObject, json_object


@json_object
class Event(JSONObject):
    """A model with a date and a time."""

    class_url = "/events/"
    id: int
    day: datetime.date
    at: datetime.time


@pytest.mark.parametrize(
    ("value", "name"),
    [(5, "int"), (1.5, "float"), (True, "bool"), ([1], "list"), ({}, "dict")],
)
def test_a_date_that_is_no_string_names_its_type(
    value: Any, name: str
) -> None:
    """The message is eazyrest's, the same on every Python version."""
    event = Event(json={"id": 1, "day": value, "at": "09:30"})
    with pytest.raises(FieldConversionError) as caught:
        _ = event.day
    assert str(caught.value).endswith(
        f"Date values must be strings, got {name}"
    )
    assert isinstance(caught.value.__cause__, TypeError)


def test_a_date_field_writes_its_calendar_date(requests_mock: Any) -> None:
    """A calendar date round-trips in extended ISO format."""
    api = API("https://dates.example/")
    event = Event(json={"id": 1, "day": "2024-04-01"}, api=api)
    assert event.day == datetime.date(2024, 4, 1)
    with pytest.raises(FieldConversionError, match="dates, got datetime"):
        event.day = datetime.datetime(2024, 4, 2, tzinfo=datetime.UTC)
    with pytest.raises(FieldConversionError, match="Date"):
        _ = Event(json={"id": 1, "day": "2024-02-30"}).day
    patch = requests_mock.patch(
        "https://dates.example/events/1/", json={"id": 1, "day": "2024-04-02"}
    )
    event.day = datetime.date(2024, 4, 2)
    event.save()
    assert patch.last_request.json() == {"day": "2024-04-02"}
    assert event.day == datetime.date(2024, 4, 2)


def test_a_time_that_is_no_string_names_its_type() -> None:
    """A time says the same of its own."""
    event = Event(json={"id": 1, "day": "2024-04-01", "at": 5})
    with pytest.raises(FieldConversionError) as caught:
        _ = event.at
    assert str(caught.value).endswith("Time values must be strings, got int")
