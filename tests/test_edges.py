"""Check the session settings kept across a reset."""

from typing import Any

import pytest
import requests

from eazyrest import API, PaginationError, follow_next_links, next_links_page

BASE = "https://edges.example.com/v1/"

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


def test_a_page_of_exactly_max_items_is_read(requests_mock: Any) -> None:
    """A page of exactly ``max_items`` items is within the limit."""
    api = API(BASE)
    api.max_items = 2
    requests_mock.get(BASE + "items/", json={"results": [1, 2], "next": None})

    assert list(next_links_page(api, api.get("items/"))) == [1, 2]
