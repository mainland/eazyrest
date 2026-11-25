"""Tests for the request deadline."""

from __future__ import annotations

from typing import Any

import pytest
from requests_mock import ANY as requests_mock_ANY

from eazyrest import API, LimitExceeded


def test_limit_defaults() -> None:
    """The request deadline defaults to five minutes."""
    assert API("https://example.com/").total_timeout == 300.0


@pytest.mark.parametrize("space", ["\xa0", "\u3000", "\x85", "\u2028"])
def test_expired_total_timeout_leaves_out_credentials_after_unicode_space(
    requests_mock: Any,
    space: str,
) -> None:
    """A base URL after Unicode whitespace is quoted without credentials.

    Requests strips the whitespace and sends the user and password, so the
    message must leave them out.

    Args:
        space: Unicode whitespace character before the base URL.
    """
    url = "http://user:dummy-pass@example.test/"
    requests_mock.register_uri(
        requests_mock_ANY, requests_mock_ANY, content=b"ok"
    )
    api = API(space + url)
    api.total_timeout = 0.0

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        api.get("/refused")

    assert "dummy-pass" not in str(raised.value)
    assert "dummy-pass" not in repr(raised.value)


def test_bytes_uri_past_the_deadline_names_the_decoded_url(
    requests_mock: Any,
) -> None:
    """A ``bytes`` URI is quoted as text, without its user and password."""
    url = "http://user:dummy-pass@example.test/"
    requests_mock.register_uri(
        requests_mock_ANY, requests_mock_ANY, content=b"ok"
    )
    api = API("http://example.invalid/")
    api.total_timeout = 0.0

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        api.get(f"{url}refused?q=1".encode())  # type: ignore[arg-type]

    message = str(raised.value)
    plain = url.replace("user:dummy-pass@", "")
    assert f"GET {plain}refused?... took at least 0.0 seconds" in message
    assert "dummy-pass" not in message
    assert "b'" not in message


@pytest.mark.parametrize("method", ["get", "post", "put", "patch", "delete"])
def test_total_timeout_error_names_the_method_of_the_request(
    requests_mock: Any,
    method: str,
) -> None:
    """The error names the method that the caller used.

    Args:
        method: Name of the API method that sends the request.
    """
    url = "http://user:dummy-pass@example.test/"
    requests_mock.register_uri(
        requests_mock_ANY, requests_mock_ANY, content=b"ok"
    )
    api = API(url)
    api.total_timeout = 0.0

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        getattr(api, method)("/refused")

    plain = url.replace("user:dummy-pass@", "")
    assert f"{method.upper()} {plain}refused took" in str(raised.value)
