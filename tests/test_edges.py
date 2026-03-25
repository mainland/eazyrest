"""Check the session settings kept across a reset."""

from __future__ import annotations

from typing import Any, Union

import pytest
import requests
from typing_extensions import TypedDict

from eazyrest import (
    API,
    JSONObject,
    json_object,
)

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


@pytest.mark.parametrize("field", ["data", "bare"])
def test_an_assigned_value_changed_later_is_sent_again(
    requests_mock: Any, field: str
) -> None:
    """A value assigned, changed, and assigned again is sent again.

    Args:
        field: Field that is assigned.
    """
    patch = requests_mock.patch(THING_URL, json=_thing().json)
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
