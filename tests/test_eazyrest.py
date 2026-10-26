"""Exercise the released model, collection, and HTTP interfaces."""

from __future__ import annotations

import datetime
from http.cookiejar import CookieJar
from typing import Any, Optional

import pytest
import requests

from eazyrest import (
    API,
    DoesNotExist,
    JSONObject,
    MultipleObjectsReturned,
    json_object,
)
from eazyrest.dateparse import parse_datetime, parse_duration

ROOT = "https://example.com/"
URL = ROOT + "users/"


@json_object
class User(JSONObject):
    """User with an integer key and a display name."""

    class_url = "/users/"

    id: int
    name: str


@json_object(field_map={"owner": "userId"}, exclude={"other"})
class Task(JSONObject):
    """Task with a related user."""

    class_url = "/tasks/"

    id: int
    owner: User
    other: str


def test_lazy_load_and_immediate_write(requests_mock: Any) -> None:
    """Read by key, update a changed field, refresh, and delete."""
    User.api = API(ROOT)
    data = {"id": 1, "name": "Ada"}
    requests_mock.get(URL + "1/", json=data)
    requests_mock.patch(URL + "1/", json={"id": 1, "name": "Grace"})
    requests_mock.delete(URL + "1/")
    user = User(id=1)
    assert user.pk == 1
    assert user.name == "Ada"
    assert user.json == data
    user.name = "Ada"
    assert requests_mock.call_count == 1
    user.name = "Grace"
    assert user.name == "Grace"
    user.refresh()
    requests_mock.get(URL + "1/", json=[data])
    assert user.name == "Ada"
    user.delete()
    assert requests_mock.last_request.method == "DELETE"


def test_queries_and_creation(requests_mock: Any) -> None:
    """Check every lookup cardinality and the create and reuse paths."""
    User.api = API(ROOT)
    data = {"id": 1, "name": "Ada"}
    requests_mock.get(URL, json=[])
    assert not User.all()
    with pytest.raises(DoesNotExist):
        User.get(id=1)
    requests_mock.post(URL, json=data)
    user, created = User.get_or_create(name="Ada")
    assert created
    assert user.name == "Ada"
    requests_mock.get(URL, json=[data])
    assert User.get(name="Ada").pk == 1
    user, created = User.get_or_create(name="Ada")
    assert not created
    assert user.pk == 1
    assert User.filter(URL)[0].pk == 1
    requests_mock.get(URL, json=[data, data])
    with pytest.raises(MultipleObjectsReturned):
        User.get()
    with pytest.raises(MultipleObjectsReturned):
        User.get_or_create()


def test_fields_and_conversions() -> None:
    """Read and write scalar and related values through the released model."""
    obj = Task(json={"id": 1, "userId": {"id": 2}})
    assert obj.owner.pk == 2
    missing = User(json={"id": 2})
    with pytest.raises(AttributeError):
        _ = missing.name
    with pytest.raises(AttributeError):
        missing.name = "absent"
    with pytest.raises(AttributeError):
        missing.unknown = 3  # type: ignore[attr-defined]
    assert obj.from_json(None, str) is None
    instant = datetime.datetime.fromtimestamp(1, datetime.UTC)
    assert obj.from_json(1, datetime.datetime) == instant
    assert obj.to_json(instant, datetime.datetime) == 1
    delta = datetime.timedelta(seconds=1)
    assert obj.from_json("1s", datetime.timedelta) == delta
    assert obj.to_json(delta, datetime.timedelta) == str(delta)
    users = obj.from_json([2, {"id": 3}], list[User])
    assert obj.to_json(users, list[User]) == [2, 3]
    assert obj.to_json(users[0], User) == 2
    assert obj.to_json(2, User) == 2
    optional: Any = Optional[User]  # noqa: UP045
    assert obj.to_json(obj.from_json(2, optional), optional) == 2


def test_session(requests_mock: Any) -> None:
    """Exercise pooling, cookie and proxy setup, and error propagation."""
    api = API(ROOT, proxy="http://proxy.example", pool_connections=2)
    assert api.session.proxies["https"] == "http://proxy.example"
    jar = CookieJar()
    api.cookies = jar
    assert api.cookies is api.session.cookies
    api.reset_session(verify=False)
    assert api.session.verify is False
    requests_mock.get(URL, status_code=404)
    with pytest.raises(requests.HTTPError):
        api.get(URL)
    api.close()


def test_date_helpers() -> None:
    """Parse durations in both grammars and dates with and without zones."""
    assert parse_duration("1h 30m") == datetime.timedelta(minutes=90)
    assert parse_duration("PT1H") == datetime.timedelta(hours=1)
    assert parse_datetime("2024-01-01").tzinfo is not None
    assert parse_datetime("2024-01-01T00:00:00Z", False).year == 2024
    with pytest.raises(ValueError, match="Could not parse"):
        parse_datetime("not a date")
