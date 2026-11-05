"""An assignment is refused the same way at every entry point."""

from __future__ import annotations

import datetime
from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

BASE = "https://assignment-refusals.example/"


class Base(JSONObject):
    """Models served by the mocked API."""


Base.register_api(API(BASE))


@json_object
class Owner(Base):
    """A related model."""

    class_url = "/owners/"
    id: int


@json_object
class Other(Base):
    """Another related model."""

    class_url = "/others/"
    id: int


@json_object(write_only={"secret"}, read_only={"stamp"})
class Thing(Base):
    """A model with a field of every kind that an assignment may name."""

    class_url = "/things/"
    id: int
    name: str
    tags: list[str]
    owner: Owner
    owners: list[Owner]
    when: datetime.datetime
    data: Any
    secret: str
    stamp: int


def test_a_refused_keyword_after_a_good_one_sends_nothing() -> None:
    """The keywords before a refused one send nothing."""
    with requests_mock.Mocker() as mock:
        with pytest.raises(AttributeError, match="read-only"):
            Thing(id=1, name="a", stamp=2)
        assert mock.call_count == 0
