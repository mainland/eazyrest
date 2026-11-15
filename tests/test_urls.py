"""Check the URL components that requests prepares before sending."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import pytest
import requests

from eazyrest import API
from eazyrest.api import (
    _is_absolute,
    _origin,
    _query_names,
    _read_url,
    _unreadable_error,
)


def test_bytes_are_read_as_requests_reads_them() -> None:
    """A URL given as bytes is decoded as UTF-8."""
    url = _read_url(b"https://h.test/x")

    assert url is not None
    assert url.url == "https://h.test/x"


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("//user:SECRET@h.test/x", requests.exceptions.MissingSchema),
        ("https://user:SECRET@h.test:99999/", requests.exceptions.InvalidURL),
        (
            "https://user:SECRET@h.test" + chr(0x2100) + "/",
            requests.exceptions.InvalidURL,
        ),
        ("https:///x", requests.exceptions.InvalidURL),
    ],
)
def test_unreadable_url_raises_the_class_that_requests_raises(
    text: str, error: type[Exception]
) -> None:
    """The error has requests' class, quotes no URL, and has no chain."""
    err = _unreadable_error(text)

    assert type(err) is error
    assert "SECRET" not in str(err)
    assert "h.test" not in str(err)
    assert err.__cause__ is None
    assert err.__context__ is None


def test_unreadable_errors_match_the_classes_of_a_real_request() -> None:
    """For each text, requests raises the class that the error has."""
    session = requests.Session()
    for text in ["//h.test/x", "https://h.test:99999/"]:
        with pytest.raises(requests.RequestException) as real:
            session.get(text)
        assert type(_unreadable_error(text)) is type(real.value)


def test_origin_of_a_url_is_the_one_that_requests_connects_to() -> None:
    """The origin is read from the prepared URL, with the default port."""
    assert _origin("https://User:x@H.test/p") == ("https", "h.test", 443)
    assert _origin("http://h.test:8080/") == ("http", "h.test", 8080)
    assert _origin("https://a.test\\@b.test/") == ("https", "a.test", 443)


@pytest.mark.parametrize(
    "text",
    [
        "https://user:SECRET@h.test:99999/",
        "//user:SECRET@h.test/",
        "https://user:SECRET@h.test" + chr(0x2100) + "/",
    ],
)
def test_origin_of_a_url_that_requests_cannot_prepare_has_no_chain(
    text: str,
) -> None:
    """The error quotes none of the URL, and a handler can catch ValueError."""
    with pytest.raises(requests.RequestException) as raised:
        _origin(text)

    assert isinstance(raised.value, ValueError)
    assert "SECRET" not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_uri_that_urlparse_rejects_raises_an_error_without_a_chain() -> None:
    """A host that normalizes to another host is refused without quoting it."""
    uri = "https://user:SECRET@h.test" + chr(0x2100) + "/x"

    with pytest.raises(requests.exceptions.InvalidURL) as raised:
        _is_absolute(uri)
    api = API("https://h.test/")
    with pytest.raises(requests.exceptions.InvalidURL) as configured:
        api.resolve_url(uri)

    for error in (raised.value, configured.value):
        assert "SECRET" not in str(error)
        assert error.__cause__ is None
        assert error.__context__ is None


def test_uri_with_a_scheme_or_a_host_is_absolute() -> None:
    """A URI is absolute if urlparse reads a scheme or a network location."""
    assert _is_absolute("https://h.test/x")
    assert _is_absolute("//h.test/x")
    assert _is_absolute(b"https://h.test/x")
    assert not _is_absolute("/x")
    assert not _is_absolute("x?y=1")


def test_query_names_are_read_from_the_prepared_url() -> None:
    """Names with an empty value count, and an unpreparable URL has none."""
    assert _query_names("https://h.test/x?a=1&b=&a=2") == {b"a", b"b"}
    assert _query_names("https://h.test:99999/x?a=1") == set()


def test_request_refuses_an_unpreparable_url_before_sending(
    requests_mock: Any,
) -> None:
    """An invalid port raises the requests error without including the URL."""
    api = API("https://h.test/")
    with pytest.raises(requests.exceptions.InvalidURL) as caught:
        api.get("https://h.test:99999/data")
    assert "h.test" not in str(caught.value)
    assert caught.value.__context__ is None
    assert requests_mock.call_count == 0


@pytest.mark.parametrize(
    ("url", "prepared", "origin"),
    [
        ("https://h.test/p", "https://h.test/p", ("https", "h.test", 443)),
        (
            "HTTP://H.test:8080",
            "http://h.test:8080/",
            ("http", "h.test", 8080),
        ),
        (
            "https://alice:hunter2@h.test/p?q=1",
            "https://alice:hunter2@h.test/p?q=1",
            ("https", "h.test", 443),
        ),
        (
            "https://h.test/a b\\c",
            "https://h.test/a%20b%5Cc",
            ("https", "h.test", 443),
        ),
        (
            "https://a.test\\@b.test/",
            "https://a.test/%5C@b.test/",
            ("https", "a.test", 443),
        ),
    ],
)
def test_server_url_is_read_as_requests_prepares_it(
    url: str, prepared: str, origin: tuple[str, str, int]
) -> None:
    """The scheme, host, and port come from the URL that requests sends.

    Args:
        url: URL that the server supplied.
        prepared: The URL after requests prepares it.
        origin: Scheme, host, and port of the prepared URL.
    """
    result = _read_url(url)

    assert result is not None
    assert result.url == prepared
    assert result.origin == origin
    assert result.is_http


@pytest.mark.parametrize(
    "url",
    [
        "ftp://alice:hunter2@h.test/p2",
        "mailto:alice:hunter2@h.test",
        "FTP:///alice:hunter2@h",
        "ftp://alice:hunter2#@h.test/",
        "alice:hunter2@h.test",
        "x:",
    ],
)
def test_server_url_with_another_scheme_has_no_host(url: str) -> None:
    """A URL that is not HTTP or HTTPS names no host or port.

    Args:
        url: URL that the server supplied.
    """
    result = _read_url(url)

    assert result is not None
    assert result.scheme == urlsplit(url).scheme.lower()
    assert result.origin is None
    assert not result.is_http


@pytest.mark.parametrize(
    "url",
    [
        "https://h.test:hunter2/",
        "https://alice:hunter2#@h.test:hunter2/",
        "https://alice:hunter2\u2215@api.test/p2",
        "https://[bad/",
        "http://alice:hunter2@/x",
        "ftp://[bad/",
        ":alice:hunter2@h.test",
    ],
)
def test_server_url_that_requests_cannot_prepare_is_refused(url: str) -> None:
    """A URL that requests cannot prepare has no reading.

    Args:
        url: URL that the server supplied.
    """
    assert _read_url(url) is None
