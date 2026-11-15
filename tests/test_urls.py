"""Check the URL components that requests prepares before sending."""

from __future__ import annotations

import pytest
import requests

from eazyrest import API
from eazyrest._urls import (
    _is_absolute,
    _origin,
    _query_names,
    _read_url,
    _unreadable_error,
)


def test_session_without_an_adapter_makes_an_http_url_unreadable() -> None:
    """A URL that begins with a control character has no adapter."""
    session = requests.Session()

    assert _read_url("\x01https://h.test/", session) is None


def test_other_scheme_with_an_adapter_is_sendable() -> None:
    """A scheme other than HTTP is readable, and sendable if mounted."""
    session = requests.Session()
    bare = _read_url("ftp://h.test/x", session)
    session.mount("ftp://", requests.adapters.HTTPAdapter())
    mounted = _read_url("ftp://h.test/x", session)

    assert bare is not None
    assert not bare.sendable
    assert mounted is not None
    assert mounted.sendable


def test_reading_without_a_session_skips_the_adapter_check() -> None:
    """A reading with no session checks only what requests prepares."""
    assert _read_url("ftp://h.test/x") is not None


def test_bytes_are_read_as_requests_reads_them() -> None:
    """A URL given as bytes is decoded as UTF-8."""
    url = _read_url(b"https://h.test/x")

    assert url is not None
    assert url.url == "https://h.test/x"


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("user:SECRET@h.test/x", requests.exceptions.InvalidSchema),
        ("ftp://user:SECRET@h.test/x", requests.exceptions.InvalidSchema),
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
    err = _unreadable_error(text, requests.Session())

    assert type(err) is error
    assert "SECRET" not in str(err)
    assert "h.test" not in str(err)
    assert err.__cause__ is None
    assert err.__context__ is None


def test_unreadable_errors_match_the_classes_of_a_real_request() -> None:
    """For each text, requests raises the class that the error has."""
    session = requests.Session()
    for text in ["user:x@h.test/x", "//h.test/x", "https://h.test:99999/"]:
        with pytest.raises(requests.RequestException) as real:
            session.get(text)
        assert type(_unreadable_error(text, session)) is type(real.value)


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
