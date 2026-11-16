"""Only HTTP and HTTPS URLs have an origin."""

from typing import Any

import pytest
import requests
import requests_mock

from eazyrest import API, RedirectError, follow_next_links
from eazyrest._urls import (
    _base_origins,
    _origin,
    _origin_matches,
    _read_url,
    _redirect_origin,
)


@pytest.mark.parametrize(
    "text",
    [
        "mock:/a",
        "mock://api.test/x",
        "MOCK://API.test:8000/x",
        "ftp://api.test/x",
        "file:///etc/passwd",
        "http+unix://%2Ftmp%2Fapp.sock/x",
        "mock:///x",
    ],
)
def test_a_url_of_another_scheme_has_no_origin(text: str) -> None:
    """The origin is read once, and only http and https URLs have one."""
    reading = _read_url(text)

    assert reading is not None
    assert reading.origin is None
    assert _origin(text) is None
    assert _base_origins(text) == set()


def test_no_origin_matches_anything() -> None:
    """A missing origin is in no set, whatever the set holds."""
    origin = ("https", "h.test", 443)

    assert _origin_matches(origin, {origin})
    assert not _origin_matches(origin, set())
    assert not _origin_matches(None, {origin})
    assert not _origin_matches(None, set())
    assert not _origin_matches(None, {None})  # type: ignore[arg-type]


def test_a_redirect_origin_of_another_scheme_is_refused() -> None:
    """An entry of the allowed origins needs an http or https scheme."""
    with pytest.raises(ValueError, match="scheme is not http or https"):
        _redirect_origin(0, "mock://cdn.test")


@pytest.mark.parametrize(
    "base",
    [
        "https://h.test/",
        "\xa0https://h.test/",
        chr(0x2003) + "https://h.test/",
    ],
    ids=["plain", "no-break space", "em space"],
)
def test_adapter_arguments_follow_the_scheme_that_requests_reads(
    base: str,
) -> None:
    """A base URL led by white space that requests strips keeps its retries."""
    api = API(base, max_retries=7)

    adapter = api.session.get_adapter("https://h.test/")
    assert isinstance(adapter, requests.adapters.HTTPAdapter)
    assert adapter.max_retries.total == 7


@pytest.mark.parametrize("base", ["h.test/v1", "http://", "https://:x/"])
def test_a_base_url_that_requests_cannot_prepare_is_refused(
    base: str,
) -> None:
    """The error is the one requests raises, and it quotes none of the URL."""
    with pytest.raises(requests.exceptions.RequestException) as raised:
        API(base)

    assert base not in str(raised.value)


EVIL = "mock://evil.test/items/?page=2"


def _make(base: str) -> tuple[API, Any]:
    """Return an API at base, with a mock adapter on every scheme used."""
    api = API(base)
    adapter = requests_mock.Adapter()
    for prefix in ("https://", "http://", "mock:"):
        api.session.mount(prefix, adapter)
    api.session.headers["X-Api-Key"] = "KEY"
    return api, adapter


def _urls(adapter: Any) -> list[str]:
    """Return the URLs that the adapter answered."""
    return [request.url for request in adapter.request_history]


BASES = {
    "hostless base": ("mock:/", "mock:/items/"),
    "hostless base with a path": ("mock:/v1/", "mock:/v1/items/"),
    "base with a host": ("mock://api.test/", "mock://api.test/items/"),
    "base with a host and a port": (
        "mock://api.test:8000/",
        "mock://api.test:8000/items/",
    ),
}


@pytest.mark.parametrize(("base", "first"), BASES.values(), ids=BASES)
def test_a_base_of_another_scheme_follows_a_link_that_allows_other_origins(
    base: str, first: str
) -> None:
    """Only ``allow_other_origins=True`` lets such a link leave."""
    api, adapter = _make(base)
    adapter.register_uri("GET", EVIL, json={"results": [2]})
    page = {"results": [1], "next": EVIL}

    assert list(
        follow_next_links(api, page, url=first, allow_other_origins=True)
    ) == [1, 2]


@pytest.mark.parametrize(("base", "start"), BASES.values(), ids=BASES)
@pytest.mark.parametrize(
    "target",
    ["mock://evil.test/b", "mock:/b", "mock://api.test/b"],
    ids=["other host", "hostless", "same host"],
)
def test_a_base_of_another_scheme_refuses_a_redirect(
    base: str, start: str, target: str
) -> None:
    """The redirect is not followed, so no header reaches its target."""
    api, adapter = _make(base)
    adapter.register_uri(
        "GET", start, status_code=302, headers={"Location": target}
    )
    adapter.register_uri("GET", target, json=["there"])

    with pytest.raises(RedirectError, match="another origin"):
        api.get(start)

    assert _urls(adapter) == [start]


@pytest.mark.parametrize("start", ["mock:/a", "mock:///a"])
def test_a_request_url_of_another_scheme_refuses_a_redirect(
    start: str,
) -> None:
    """A caller's hostless URL under an https base names no origin."""
    api, adapter = _make("https://api.test/")
    adapter.register_uri(
        "GET",
        start,
        status_code=302,
        headers={"Location": "mock://evil.test/b"},
    )
    adapter.register_uri("GET", "mock://evil.test/b", json=["there"])

    with pytest.raises(RedirectError, match="another origin"):
        api.get(start)

    assert not any("evil.test" in url for url in _urls(adapter))


def test_a_redirect_of_a_page_link_of_another_scheme_is_refused() -> None:
    """With other origins allowed, a link's redirect still needs an origin."""
    api, adapter = _make("https://api.test/")
    adapter.register_uri(
        "GET",
        "mock:/items/",
        status_code=302,
        headers={"Location": "mock://evil.test/p"},
    )
    adapter.register_uri("GET", "mock://evil.test/p", json={"results": [3]})
    page = {"results": [1], "next": "mock:/items/"}

    with pytest.raises(RedirectError):
        list(
            follow_next_links(
                api,
                page,
                url="https://api.test/items/",
                allow_other_origins=True,
            )
        )

    assert not any("evil.test" in url for url in _urls(adapter))
