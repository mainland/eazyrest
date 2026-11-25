"""Tests for the request deadline."""

from __future__ import annotations

import http.server
import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from requests_mock import ANY as requests_mock_ANY
from urllib3.util import Timeout

from eazyrest import API, LimitExceeded
from eazyrest.api import _Budget


def test_limit_defaults() -> None:
    """The request deadline defaults to five minutes."""
    assert API("https://example.com/").total_timeout == 300.0


@pytest.fixture
def local_server() -> Iterator[Callable[[Any], str]]:
    """Serve requests with a handler function on a local port.

    Yields:
        Function that installs a handler, which receives the request handler
        object, and returns the server's base URL.
    """
    servers: list[http.server.ThreadingHTTPServer] = []

    def start(handle: Any) -> str:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                handle(self)

            do_HEAD = do_GET

            def log_message(self, *args: Any) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        ).start()
        return f"http://127.0.0.1:{server.server_address[1]}/"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_urllib3_timeout_is_sent_with_total_timeout(
    local_server: Callable[[Any], str],
) -> None:
    """A ``urllib3.Timeout`` is accepted while ``total_timeout`` is set."""

    def ok(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "2")
        handler.end_headers()
        handler.wfile.write(b"{}")

    api = API(local_server(ok))

    resp = api.get("/", timeout=Timeout(connect=1, read=2))

    assert resp.status_code == 200


@pytest.mark.parametrize(
    ("total", "connect", "read"),
    [(100.0, 1, 2), (0.5, 1, 2), (0.5, 0.25, 0.125)],
    ids=["within", "capped", "shorter"],
)
def test_urllib3_timeout_parts_are_capped_by_the_time_remaining(
    total: float, connect: float, read: float
) -> None:
    """Each set part of a ``urllib3.Timeout`` is at most the time remaining.

    Args:
        total: ``total_timeout``.
        connect: Connect timeout of the request.
        read: Read timeout of the request.
    """
    capped = _Budget(total).timeout(Timeout(connect=connect, read=read))

    assert capped.connect_timeout == pytest.approx(
        min(connect, total), abs=0.1
    )
    assert capped.read_timeout == pytest.approx(min(read, total), abs=0.1)


@pytest.mark.parametrize(
    "timeout",
    [Timeout(read=2), Timeout(connect=1), Timeout(connect=None, read=None)],
    ids=["connect-unset", "read-unset", "none"],
)
def test_unset_urllib3_timeout_parts_wait_for_the_time_remaining(
    timeout: Timeout,
) -> None:
    """A part that is unset, or ``None``, ends at the deadline.

    Args:
        timeout: Timeout with a part that waits without a limit.
    """
    capped = _Budget(0.5).timeout(timeout)

    assert capped.connect_timeout is not None
    assert 0 < capped.connect_timeout <= 0.5
    assert capped.read_timeout is not None
    assert 0 < capped.read_timeout <= 0.5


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
