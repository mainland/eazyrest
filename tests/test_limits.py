"""Tests for the request deadline."""

from __future__ import annotations

import http.server
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
import requests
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
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}/"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_trickling_body_hits_total_timeout(
    local_server: Callable[[Any], str],
) -> None:
    """A body that arrives a byte at a time cannot outlast ``total_timeout``.

    Each byte arrives well within the read timeout, so only the total limit
    stops the request.
    """
    stop = threading.Event()

    def trickle(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "1000")
        handler.end_headers()
        for _ in range(1000):
            if stop.is_set():
                return
            try:
                handler.wfile.write(b"x")
                handler.wfile.flush()
            except OSError:
                return
            time.sleep(0.02)

    api = API(local_server(trickle))
    api.timeout = 5
    api.total_timeout = 0.3
    started = time.monotonic()

    try:
        with pytest.raises(LimitExceeded, match="total_timeout"):
            api.get("/slow")
    finally:
        stop.set()

    assert time.monotonic() - started < 2


def test_truncated_response_keeps_requests_exception_type(
    local_server: Callable[[Any], str],
) -> None:
    """Bounded reads translate urllib3 failures as Requests normally does."""

    def truncated(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "10")
        handler.end_headers()
        handler.wfile.write(b"part")

    api = API(local_server(truncated))

    with pytest.raises(requests.exceptions.ChunkedEncodingError):
        api.get("/truncated")


def test_invalid_compression_keeps_requests_exception_type(
    local_server: Callable[[Any], str],
) -> None:
    """A bad compressed body still raises Requests' decoding exception."""

    def invalid(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Encoding", "gzip")
        handler.end_headers()
        handler.wfile.write(b"invalid gzip")

    api = API(local_server(invalid))

    with pytest.raises(requests.exceptions.ContentDecodingError):
        api.get("/invalid")


def test_body_timeout_keeps_requests_exception_type(
    local_server: Callable[[Any], str],
) -> None:
    """A socket timeout while reading a body remains a ConnectionError."""

    def stalled(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "10")
        handler.end_headers()
        handler.wfile.write(b"part")
        handler.wfile.flush()
        time.sleep(0.2)

    api = API(local_server(stalled))
    api.timeout = 0.03

    with pytest.raises(requests.ConnectionError):
        api.get("/stalled")


def test_body_stalled_until_the_deadline_raises_limit_exceeded(
    local_server: Callable[[Any], str],
) -> None:
    """A body that stalls until ``total_timeout`` raises ``LimitExceeded``.

    Without a ``timeout`` of its own, the socket waits as long as the total
    time allows, so the read times out at the deadline.
    """

    def stalled(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "1000")
        handler.end_headers()
        handler.wfile.write(b"x" * 10)
        handler.wfile.flush()
        time.sleep(1)

    api = API(local_server(stalled))
    api.timeout = None
    api.total_timeout = 0.2

    with pytest.raises(LimitExceeded, match="total_timeout"):
        api.get("/stalled")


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


def _digest_challenge(handler: Any, body: bytes, pause: float = 0.0) -> None:
    """Answer a request with a digest challenge, and a body sent slowly.

    Args:
        handler: Request handler.
        body: Body of the 401 response.
        pause: Seconds to wait after each byte of the body.
    """
    if "Authorization" in handler.headers:
        handler.send_response(200)
        handler.send_header("Content-Length", "2")
        handler.end_headers()
        handler.wfile.write(b"{}")
        return
    handler.send_response(401)
    handler.send_header(
        "WWW-Authenticate", 'Digest realm="r", nonce="n", qop="auth"'
    )
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    try:
        for index in range(len(body)):
            handler.wfile.write(body[index : index + 1])
            handler.wfile.flush()
            time.sleep(pause)
    except OSError:
        pass


def test_slow_digest_challenge_hits_total_timeout(
    local_server: Callable[[Any], str],
) -> None:
    """A challenge body that trickles in cannot outlast ``total_timeout``."""
    api = API(local_server(lambda h: _digest_challenge(h, b"x" * 500, 0.02)))
    api.session.auth = requests.auth.HTTPDigestAuth("user", "dummy")
    api.total_timeout = 0.3
    started = time.monotonic()

    with pytest.raises(LimitExceeded, match="total_timeout"):
        api.get("/x")

    assert time.monotonic() - started < 2


def _redirect(handler: Any, body: bytes, pause: float = 0.0) -> None:
    """Answer a request with a 302, and a body sent slowly.

    Args:
        handler: Request handler.
        body: Body of the redirect.
        pause: Seconds to wait after each byte of the body.
    """
    handler.send_response(302)
    handler.send_header("Location", "/next")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    try:
        for index in range(len(body)):
            handler.wfile.write(body[index : index + 1])
            handler.wfile.flush()
            time.sleep(pause)
    except OSError:
        pass


def test_slow_unfollowed_streamed_redirect_hits_total_timeout(
    local_server: Callable[[Any], str],
) -> None:
    """A redirect body that trickles in cannot outlast ``total_timeout``."""
    api = API(local_server(lambda h: _redirect(h, b"x" * 500, 0.02)))
    api.total_timeout = 0.3
    started = time.monotonic()

    with pytest.raises(LimitExceeded, match="total_timeout"):
        api.get("/x", stream=True, allow_redirects=False)

    assert time.monotonic() - started < 2


def test_each_part_of_a_timeout_pair_is_capped() -> None:
    """A ``(connect, read)`` pair is reduced to the remaining budget."""
    assert _Budget(5.0).timeout((9.0, 9.0)) == pytest.approx(
        (5.0, 5.0), abs=0.5
    )


@pytest.mark.parametrize(
    ("timeout", "expected"),
    [(None, 5.0), (2.0, 2.0), (9.0, 5.0), ((1.0, None), (1.0, 5.0))],
)
def test_total_timeout_caps_request_timeout(
    timeout: Any, expected: Any
) -> None:
    """Each part of a request's timeout ends by the request's deadline.

    Args:
        timeout: Timeout that the request would otherwise use.
        expected: Timeout with the remaining time, about 5 seconds, as its
            cap.
    """
    budget = _Budget(5.0)

    assert budget.timeout(timeout) == pytest.approx(expected, abs=0.5)
    assert _Budget(None).timeout(timeout) == timeout


def test_the_api_sends_no_head_request() -> None:
    """There is no method for one, so the redirect policy names only a GET."""
    assert not hasattr(API, "head")
    assert not hasattr(API, "request")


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
