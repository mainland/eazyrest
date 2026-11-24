"""Only HTTP and HTTPS URLs have an origin."""

import pytest
import requests

from eazyrest import API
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
