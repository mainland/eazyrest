"""Check the session settings kept across a reset."""

from __future__ import annotations

import datetime
from collections.abc import Callable
from typing import Any, Union

import pytest
import requests
from typing_extensions import TypedDict

from eazyrest import (
    API,
    FieldConversionError,
    JSONObject,
    PaginationError,
    follow_next_links,
    json_object,
    next_links_page,
)
from eazyrest.api import _Budget

BASE = "https://edges.example.com/v1/"


class EdgeBase(JSONObject):
    """Base of the models in this module."""


EdgeBase.register_api(API(BASE))


class Window(TypedDict):
    """``TypedDict`` whose undeclared keys pass through."""

    size: int


@json_object
class Thing(EdgeBase):
    """Model with fields whose values eazyrest passes through."""

    class_url = "/things/"

    id: int
    data: Any
    bare: dict  # type: ignore[type-arg]
    either: Union[int, list]  # type: ignore[type-arg]  # noqa: UP007
    window: Window


THING_URL = BASE + "things/1/"


def _thing() -> Any:
    """Return a ``Thing`` whose values hold nested containers.

    Returns:
        The object.
    """
    return Thing(
        json={
            "id": 1,
            "data": {"a": {"b": [1]}},
            "bare": {"a": {"b": [1]}},
            "either": [[1]],
            "window": {"size": 1, "other": {"k": [1]}},
        }
    )


def _append_to_b(value: Any) -> None:
    """Change a nested list in place.

    Args:
        value: Value whose ``["a"]["b"]`` is a list.
    """
    value["a"]["b"].append(2)


CHANGES: list[tuple[str, Callable[[Any], None], Any]] = [
    ("data", _append_to_b, {"a": {"b": [1, 2]}}),
    ("bare", _append_to_b, {"a": {"b": [1, 2]}}),
    ("either", lambda value: value[0].append(2), [[1, 2]]),
    (
        "window",
        lambda value: value["other"]["k"].append(2),
        {"size": 1, "other": {"k": [1, 2]}},
    ),
]


@pytest.mark.parametrize(("field", "change", "sent"), CHANGES)
def test_a_nested_change_in_place_is_saved(
    requests_mock: Any, field: str, change: Callable[[Any], None], sent: Any
) -> None:
    """A change deep inside a value that passes through is saved.

    Args:
        field: Field whose value changes.
        change: Change made in place.
        sent: The field's JSON that ``save()`` sends.
    """
    patch = requests_mock.patch(THING_URL, status_code=204)
    thing = _thing()

    change(getattr(thing, field))
    thing.save()

    assert patch.last_request.json() == {field: sent}


@pytest.mark.parametrize(("field", "change", "sent"), CHANGES)
def test_json_does_not_show_an_unsaved_change(
    field: str, change: Callable[[Any], None], sent: Any
) -> None:
    """A change made in place is not in ``json`` before ``save()``.

    Args:
        field: Field whose value changes.
        change: Change made in place.
        sent: Ignored.
    """
    thing = _thing()
    before = _thing().json[field]

    change(getattr(thing, field))

    assert thing.json[field] == before


@pytest.mark.parametrize("field", ["data", "bare"])
def test_a_value_changed_twice_is_saved_twice(
    requests_mock: Any, field: str
) -> None:
    """A second change after a save is saved too.

    Args:
        field: Field whose value changes.
    """
    patch = requests_mock.patch(THING_URL, status_code=204)
    thing = _thing()

    value = getattr(thing, field)
    value["x"] = 1
    thing.save()
    value["y"] = 2
    thing.save()

    assert [request.json() for request in patch.request_history] == [
        {field: {"a": {"b": [1]}, "x": 1}},
        {field: {"a": {"b": [1]}, "x": 1, "y": 2}},
    ]


@pytest.mark.parametrize("field", ["data", "bare"])
def test_an_assigned_value_changed_later_is_sent_again(
    requests_mock: Any, field: str
) -> None:
    """A value assigned, changed, and assigned again is sent again.

    Args:
        field: Field that is assigned.
    """
    patch = requests_mock.patch(THING_URL, status_code=204)
    thing = _thing()

    mine: dict[str, list[int]] = {"n": [1]}
    setattr(thing, field, mine)
    thing.save()
    mine["n"].append(2)
    setattr(thing, field, mine)
    thing.save()

    assert [request.json() for request in patch.request_history] == [
        {field: {"n": [1]}},
        {field: {"n": [1, 2]}},
    ]


def test_a_body_of_exactly_the_limit_is_read(requests_mock: Any) -> None:
    """A body of exactly ``max_response_bytes`` bytes is not too large."""
    body = b'{"id": 1}'
    requests_mock.get(BASE + "x", content=body)
    api = API(BASE)
    api.max_response_bytes = len(body)

    assert api.get("x").json() == {"id": 1}


def test_a_link_to_where_a_redirect_ended_is_a_cycle(
    requests_mock: Any,
) -> None:
    """A next link to the final URL of a redirected page was already read."""
    api = API(BASE)
    requests_mock.get(
        BASE + "items/", json={"results": [1], "next": BASE + "items?page=2"}
    )
    requests_mock.get(
        BASE + "items?page=2",
        status_code=307,
        headers={"Location": BASE + "items/?page=2"},
    )
    second = requests_mock.get(
        BASE + "items/?page=2",
        json={"results": [2], "next": BASE + "items/?page=2"},
    )
    first = api.get("items/")

    with pytest.raises(PaginationError, match="already read"):
        list(follow_next_links(api, first.json(), url="items/"))

    assert second.call_count == 1


@json_object
class Shop(EdgeBase):
    """Model with a time field."""

    class_url = "/shops/"

    id: int
    opens: datetime.time


@pytest.mark.parametrize(
    "text", ["09:30:00+00:99", "09:30:00-00:60", "09:30+23:75"]
)
def test_a_time_offset_has_fewer_than_sixty_minutes(text: str) -> None:
    """A UTC offset's minutes must be under 60.

    Args:
        text: Time with an offset out of range.
    """
    shop = Shop(json={"id": 1, "opens": text})

    with pytest.raises(FieldConversionError, match="offset out of range"):
        _ = shop.opens


def test_each_part_of_a_timeout_pair_is_capped() -> None:
    """A ``(connect, read)`` pair is reduced to the remaining budget."""
    assert _Budget(None, 5.0).timeout((9.0, 9.0)) == pytest.approx(
        (5.0, 5.0), abs=0.5
    )


SESSION_SETTINGS: dict[str, Any] = {
    "headers": {"X-Key": "k"},
    "auth": ("user", "password"),
    "proxies": {"https": "http://proxy.example.com:3128"},
    "hooks": {"response": [print]},
    "params": {"format": "json"},
    "verify": "/path/ca.pem",
    "cert": "/path/client.pem",
    "stream": True,
    "trust_env": False,
    "max_redirects": 3,
}


def test_the_session_settings_are_requests_own() -> None:
    """The settings below are every setting that requests' session has."""
    assert set(SESSION_SETTINGS) | {"cookies"} == set(
        requests.Session.__attrs__
    ) - {"adapters"}


@pytest.mark.parametrize("name", sorted(SESSION_SETTINGS))
def test_reset_session_keeps_every_setting(name: str) -> None:
    """A new session keeps each setting of the one it replaces.

    Args:
        name: Setting of ``requests.Session``.
    """
    api = API("https://example.com/")
    setattr(api.session, name, SESSION_SETTINGS[name])

    api.reset_session()

    assert getattr(api.session, name) == SESSION_SETTINGS[name]


def test_a_scheme_relative_uri_is_not_a_path(requests_mock: Any) -> None:
    """``//host/path`` is not sent to the base URL's host."""
    api = API("https://example.com/v1/")

    with pytest.raises(requests.exceptions.MissingSchema):
        api.get("//other.example.net/x")

    assert requests_mock.call_count == 0


def test_a_page_of_exactly_max_items_is_read(requests_mock: Any) -> None:
    """A page of exactly ``max_items`` items is within the limit."""
    api = API(BASE)
    api.max_items = 2
    requests_mock.get(BASE + "items/", json={"results": [1, 2], "next": None})

    assert list(next_links_page(api, api.get("items/"))) == [1, 2]
