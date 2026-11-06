"""Tests for the request deadline and response size limit."""

from __future__ import annotations

import gc
import gzip
import http.server
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
import requests
from hypothesis import given
from hypothesis import strategies as st
from urllib3.util import Retry, Timeout

from eazyrest import (
    API,
    JSONObject,
    LimitExceeded,
    RedirectError,
    follow_link_headers,
    follow_next_links,
    json_object,
)
from eazyrest.api import _Budget


def test_limit_defaults() -> None:
    """A request defaults to five minutes and 16 MiB of response bodies."""
    api = API("https://example.com/")
    assert api.max_response_bytes == 16 * 1024 * 1024
    assert api.total_timeout == 300.0
    assert api.max_json_depth == 128
    assert api.max_pages == 1000
    assert api.max_items == 100_000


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


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
@pytest.mark.parametrize("limit", [1, 2])
def test_response_size_limit_counts_decoded_bytes(
    local_server: Callable[[Any], str], encoding: str, limit: int
) -> None:
    """The limit counts decoded bytes even when the declared length differs."""
    plain = b"ok"
    wire = gzip.compress(plain) if encoding == "gzip" else plain

    def serve(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Encoding", encoding)
        handler.send_header("Content-Length", f"{len(wire):04d}")
        handler.end_headers()
        handler.wfile.write(wire)

    with API(local_server(serve)) as api:
        api.max_response_bytes = limit
        if limit < len(plain):
            with pytest.raises(LimitExceeded, match="max_response_bytes"):
                api.get("/")
        else:
            assert api.get("/").content == plain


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
    capped = _Budget(None, total).timeout(Timeout(connect=connect, read=read))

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
    capped = _Budget(None, 0.5).timeout(timeout)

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
    assert _Budget(None, 5.0).timeout((9.0, 9.0)) == pytest.approx(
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
    budget = _Budget(None, 5.0)

    assert budget.timeout(timeout) == pytest.approx(expected, abs=0.5)
    assert _Budget(None, None).timeout(timeout) == timeout


def test_the_api_sends_no_head_request() -> None:
    """There is no method for one, so the redirect policy names only a GET."""
    assert not hasattr(API, "head")
    assert not hasattr(API, "request")


def _unavailable_once(attempts: list[str], body: bytes = b"") -> Any:
    """Return a handler that answers 503 once and then a JSON object.

    Args:
        attempts: List to which each request's path is appended.
        body: Body of the 503 response.

    Returns:
        Handler for ``local_server``.
    """

    def handle(handler: Any) -> None:
        attempts.append(handler.path)
        if len(attempts) == 1:
            handler.send_response(503)
            handler.send_header("Retry-After", "0")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
            return
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", "2")
        handler.end_headers()
        handler.wfile.write(b"{}")

    return handle


def test_retry_without_total_timeout_still_sleeps_and_retries(
    local_server: Callable[[Any], str],
) -> None:
    """Removing the time limit leaves urllib3's own retry delays in place."""
    attempts: list[str] = []
    api = API(
        local_server(_unavailable_once(attempts)),
        max_retries=Retry(total=1, status_forcelist=[503]),
    )
    api.total_timeout = None

    assert api.get("/retry").json() == {}
    assert attempts == ["/retry", "/retry"]


def test_session_used_directly_still_retries(
    local_server: Callable[[Any], str],
) -> None:
    """The API's adapter retries a request sent outside the API's budget."""
    attempts: list[str] = []
    base = local_server(_unavailable_once(attempts))
    api = API(base, max_retries=Retry(total=1, status_forcelist=[503]))

    assert api.session.get(f"{base}retry").status_code == 200
    assert attempts == ["/retry", "/retry"]


def test_exhausted_retry_body_obeys_the_size_limit(
    local_server: Callable[[Any], str],
) -> None:
    """The body of the attempt that exhausts the retries is bounded too."""
    attempts: list[str] = []
    api = API(
        local_server(_unavailable_once(attempts, b"x" * 200)),
        max_retries=Retry(total=0, status_forcelist=[503]),
    )
    api.max_response_bytes = 100

    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/retry")

    assert attempts == ["/retry"]


def test_connection_retries_keep_requests_exception_type() -> None:
    """A retried connection failure, which has no response, is not a limit."""
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    api = API(f"http://127.0.0.1:{port}/", max_retries=Retry(total=1))

    with pytest.raises(requests.ConnectionError):
        api.get("/refused")


class _FakeClock:
    """A clock that moves only when the test or a sleep moves it."""

    def __init__(self) -> None:
        """Start the clock at zero."""
        self.now = 0.0

    def monotonic(self) -> float:
        """Return the fake time.

        Returns:
            Seconds since the clock started.
        """
        return self.now

    def sleep(self, seconds: float) -> None:
        """Advance the fake time instead of waiting.

        Args:
            seconds: Seconds to advance.
        """
        self.now += seconds


@pytest.mark.parametrize(
    ("expire", "expected", "attempts"),
    [
        (False, requests.exceptions.RetryError, 2),
        (True, LimitExceeded, 1),
    ],
)
def test_retry_budget_distinguishes_exhaustion_from_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
    local_server: Callable[[Any], str],
    expire: bool,
    expected: type[Exception],
    attempts: int,
) -> None:
    """Use the clock to control whether the first response uses the budget."""
    clock = _FakeClock()
    monkeypatch.setattr("eazyrest.api.time", clock)
    paths: list[str] = []

    def unavailable(handler: Any) -> None:
        paths.append(handler.path)
        if expire:
            clock.now = 5.0
        handler.send_response(503)
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    api = API(
        local_server(unavailable),
        max_retries=Retry(total=1, status_forcelist=[503]),
    )
    api.total_timeout = 5.0

    with pytest.raises(expected) as raised:
        api.get("/retry")

    if isinstance(raised.value, LimitExceeded):
        assert raised.value.limit == "total_timeout"
    assert paths == ["/retry"] * attempts


def _refused_url() -> str:
    """Return the URL of a port that refuses connections, with credentials.

    Returns:
        A URL whose user and password no message may quote.
    """
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    return f"http://user:dummy-pass@127.0.0.1:{port}/"


def test_retry_without_a_response_past_the_deadline_names_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A connection error that retries after the deadline names its request."""
    clock = _FakeClock()
    monkeypatch.setattr("eazyrest.api.time", clock)
    timeout = _Budget.timeout

    def timeout_then_expire(budget: _Budget, value: Any) -> Any:
        capped = timeout(budget, value)
        clock.now = 100.0
        return capped

    monkeypatch.setattr(_Budget, "timeout", timeout_then_expire)
    url = _refused_url()
    api = API(url, max_retries=Retry(total=1))
    api.total_timeout = 5.0

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        api.get("/refused")

    assert (
        f"GET {url.replace('user:dummy-pass@', '')}refused took at least "
        "5.0 seconds"
    ) in str(raised.value)


@pytest.mark.parametrize("space", ["\xa0", "\u3000", "\x85", "\u2028"])
def test_expired_total_timeout_leaves_out_credentials_after_unicode_space(
    space: str,
) -> None:
    """A base URL after Unicode whitespace is quoted without credentials.

    Requests strips the whitespace and sends the user and password, so the
    message must leave them out.

    Args:
        space: Unicode whitespace character before the base URL.
    """
    url = _refused_url()
    api = API(space + url)
    api.total_timeout = 0.0

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        api.get("/refused")

    assert "dummy-pass" not in str(raised.value)
    assert "dummy-pass" not in repr(raised.value)


def test_retry_wait_past_the_deadline_names_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A backoff that runs out the deadline raises with the request named."""
    clock = _FakeClock()
    monkeypatch.setattr("eazyrest.api.time", clock)
    url = _refused_url()
    api = API(url, max_retries=Retry(total=5, backoff_factor=1))
    api.total_timeout = 5.0

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        api.post("/refused", json={})

    assert clock.now == 5.0
    assert (
        f"POST {url.replace('user:dummy-pass@', '')}refused took at least "
        "5.0 seconds"
    ) in str(raised.value)


def _retried_response_api(
    local_server: Callable[[Any], str], body: bytes = b""
) -> tuple[API, str]:
    """Return an API whose first response is a 503 that the retry policy sees.

    Args:
        local_server: Fixture that serves a handler.
        body: Body of the 503 response.

    Returns:
        The API, with a ``total_timeout`` of 5 seconds and one retry on 503,
        and its base URL.
    """
    base = local_server(_unavailable_once([], body))
    api = API(base, max_retries=Retry(total=1, status_forcelist=[503]))
    api.total_timeout = 5.0
    return api, base


def test_retried_response_past_the_deadline_names_the_request(
    monkeypatch: pytest.MonkeyPatch, local_server: Callable[[Any], str]
) -> None:
    """A 503 that arrives after the deadline is named by its full URL."""
    clock = _FakeClock()
    monkeypatch.setattr("eazyrest.api.time", clock)
    timeout = _Budget.timeout

    def timeout_then_expire(budget: _Budget, value: Any) -> Any:
        capped = timeout(budget, value)
        clock.now = 100.0
        return capped

    monkeypatch.setattr(_Budget, "timeout", timeout_then_expire)
    api, base = _retried_response_api(local_server)

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        api.get("/retry?q=1")

    assert f"GET {base}retry?... took at least 5.0 seconds" in str(
        raised.value
    )


def test_retried_response_body_past_the_deadline_names_the_request(
    monkeypatch: pytest.MonkeyPatch, local_server: Callable[[Any], str]
) -> None:
    """A 503 body that is read after the deadline is named by its full URL."""
    clock = _FakeClock()
    monkeypatch.setattr("eazyrest.api.time", clock)
    read_body = _Budget.read_body

    def expire_then_read(
        budget: _Budget, resp: requests.Response, held: bool = True
    ) -> None:
        clock.now = 100.0
        read_body(budget, resp, held)

    monkeypatch.setattr(_Budget, "read_body", expire_then_read)
    api, base = _retried_response_api(local_server, b"x" * 10)

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        api.get("/retry?q=1")

    assert f"GET {base}retry?... took at least 5.0 seconds" in str(
        raised.value
    )


def test_retried_response_over_the_size_limit_names_the_request(
    local_server: Callable[[Any], str],
) -> None:
    """A 503 body that is too large is named by its full URL."""
    api, base = _retried_response_api(local_server, b"x" * 200)
    api.max_response_bytes = 100

    with pytest.raises(LimitExceeded, match="max_response_bytes") as raised:
        api.get("/retry?q=1")

    assert f"The response to GET {base}retry?... is larger" in str(
        raised.value
    )


def test_bytes_uri_past_the_deadline_names_the_decoded_url() -> None:
    """A ``bytes`` URI is quoted as text, without its user and password."""
    url = _refused_url()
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
    method: str,
) -> None:
    """The error names the method that the caller used.

    Args:
        method: Name of the API method that sends the request.
    """
    url = _refused_url()
    api = API(url)
    api.total_timeout = 0.0

    with pytest.raises(LimitExceeded, match="total_timeout") as raised:
        getattr(api, method)("/refused")

    plain = url.replace("user:dummy-pass@", "")
    assert f"{method.upper()} {plain}refused took" in str(raised.value)


def test_redirect_guard_without_a_budget_checks_only_redirects(
    requests_mock: Any,
) -> None:
    """The guard's hooks check origins even without a budget.

    ``API`` passes each request's budget, which also limits the body of a
    redirect, as ``api.get()`` shows. Hooks made without one, for a request
    sent through the session directly, still refuse an unsafe redirect but
    leave the body alone.
    """
    api = API("https://example.com/v1/")
    api.max_response_bytes = 10
    requests_mock.get(
        "https://example.com/v1/a",
        status_code=302,
        headers={"Location": "/v1/b"},
        text="x" * 100,
    )
    requests_mock.get("https://example.com/v1/b", json={"id": 1})
    requests_mock.get(
        "https://example.com/v1/elsewhere",
        status_code=302,
        headers={"Location": "https://evil.example.net/"},
    )
    evil = requests_mock.get("https://evil.example.net/", json={})

    with pytest.raises(LimitExceeded):
        api.get("a")

    url = "https://example.com/v1/a"
    resp = api.session.get(url, hooks=api._guard_redirects(url, None))
    assert resp.json() == {"id": 1}

    url = "https://example.com/v1/elsewhere"
    with pytest.raises(RedirectError, match="redirect_origins"):
        api.session.get(url, hooks=api._guard_redirects(url, None))
    assert not evil.called


def test_a_body_of_exactly_the_limit_is_read(requests_mock: Any) -> None:
    """A body of exactly ``max_response_bytes`` bytes is not too large."""
    body = b'{"id": 1}'
    requests_mock.get("https://edges.example.com/v1/" + "x", content=body)
    api = API("https://edges.example.com/v1/")
    api.max_response_bytes = len(body)

    assert api.get("x").json() == {"id": 1}


@pytest.mark.parametrize("declared", [True, False])
def test_large_response_raises(requests_mock: Any, declared: bool) -> None:
    """A body larger than ``max_response_bytes`` raises before decoding.

    Args:
        declared: Whether the response declares its length.
    """
    api = API("https://example.com/")
    api.max_response_bytes = 100
    headers = {"Content-Length": "200"} if declared else {}
    requests_mock.get(
        "https://example.com/big", content=b"x" * 200, headers=headers
    )

    with pytest.raises(LimitExceeded, match="max_response_bytes") as info:
        api.get("/big")

    assert info.value.limit == "max_response_bytes"


@pytest.mark.parametrize(
    ("declared", "raises"),
    [("\u00b2", False), ("9" * 5000, True)],
    ids=["superscript-digit", "huge"],
)
def test_odd_content_lengths_are_read_safely(
    requests_mock: Any, declared: str, raises: bool
) -> None:
    """A length that ``int()`` would refuse, or read slowly, is handled.

    A superscript digit is a digit to ``str.isdigit()`` but not to ``int()``,
    and a length of thousands of digits exceeds ``int()``'s limit.

    Args:
        declared: The ``Content-Length`` header.
        raises: Whether the length exceeds the limit.
    """
    api = API("https://example.com/")
    api.max_response_bytes = 100
    requests_mock.get(
        "https://example.com/odd",
        content=b"{}",
        headers={"Content-Length": declared},
    )

    if raises:
        with pytest.raises(LimitExceeded, match="max_response_bytes"):
            api.get("/odd")
    else:
        assert api.get("/odd").json() == {}


def test_response_within_limit_is_read(requests_mock: Any) -> None:
    """A body no larger than the limit reads as usual."""
    api = API("https://example.com/")
    api.max_response_bytes = 9
    requests_mock.get("https://example.com/ok", json={"a": 1})

    assert api.get("/ok").json() == {"a": 1}


def test_streamed_response_is_not_limited(requests_mock: Any) -> None:
    """A request that streams reads its own body, without the size limit."""
    api = API("https://example.com/")
    api.max_response_bytes = 10
    requests_mock.get("https://example.com/big", content=b"x" * 200)

    resp = api.get("/big", stream=True)

    assert resp.raw.read() == b"x" * 200


@pytest.mark.parametrize("status", [500, 302])
def test_streamed_request_bounds_the_bodies_eazyrest_reads(
    requests_mock: Any, status: int
) -> None:
    """A streamed request still bounds a failure's and a redirect's body.

    eazyrest reads a failure's body for the error, and requests reads a
    redirect's before it follows it, whatever ``stream`` is.

    Args:
        status: Status of the response with the large body.
    """
    api = API("https://example.com/")
    api.max_response_bytes = 10
    requests_mock.get(
        "https://example.com/big",
        status_code=status,
        content=b"x" * 200,
        headers={"Location": "https://example.com/ok"},
    )
    requests_mock.get("https://example.com/ok", content=b"y" * 200)

    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/big", stream=True)


def test_large_redirect_body_raises(requests_mock: Any) -> None:
    """A redirect's body counts too, because requests reads it."""
    api = API("https://example.com/")
    api.max_response_bytes = 100
    requests_mock.get(
        "https://example.com/a",
        status_code=302,
        headers={"Location": "/b"},
        content=b"x" * 200,
    )
    after = requests_mock.get("https://example.com/b", json={})

    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/a")

    assert not after.called


@pytest.mark.parametrize(
    ("sizes", "raises"),
    [([40, 40, 20], False), ([40, 40, 21], True), ([60, 60], True)],
    ids=["at-limit", "final-body-over", "redirect-bodies-over"],
)
def test_bodies_of_one_request_share_the_size_limit(
    requests_mock: Any, sizes: list[int], raises: bool
) -> None:
    """The bodies of a request, redirects included, total at most the limit.

    Requests keeps each redirect's body in ``resp.history``, so a limit on each
    body alone would let one request hold it once per redirect.

    Args:
        sizes: Body sizes of the redirects and then the final response.
        raises: Whether the bodies together exceed the limit.
    """
    api = API("https://example.com/")
    api.max_response_bytes = 100
    *redirects, last = sizes
    for hop, size in enumerate(redirects):
        requests_mock.get(
            f"https://example.com/hop{hop}",
            status_code=307,
            headers={"Location": f"/hop{hop + 1}"},
            content=b"x" * size,
        )
    requests_mock.get(
        f"https://example.com/hop{len(redirects)}", content=b"y" * last
    )

    if raises:
        with pytest.raises(LimitExceeded, match="max_response_bytes"):
            api.get("/hop0")
    else:
        resp = api.get("/hop0")
        held = sum(len(hop.content) for hop in (*resp.history, resp))
        assert held == 100


def _nested(depth: int) -> str:
    """Return JSON text of arrays nested ``depth`` levels deep.

    Args:
        depth: Number of nested arrays.

    Returns:
        JSON text.
    """
    return "[" * depth + "]" * depth


class LimitBase(JSONObject):
    """Base class of the models of these tests."""


LimitBase.register_api(API("https://example.com/v1/"))


@json_object
class Box(LimitBase):
    """Model whose responses these tests make deep."""

    class_url = "/boxes/"

    id: int
    contents: list[Any]


@pytest.mark.parametrize("depth", [130, 100_000])
def test_deep_json_raises(requests_mock: Any, depth: int) -> None:
    """JSON nested deeper than ``max_json_depth`` raises.

    Args:
        depth: Nesting depth of the field's value. The second is deeper than
            Python's decoder can read.
    """
    # The decoder reaches the recursion limit, where a finalizer that the
    # garbage collector ran, such as one of a connection pool that an earlier
    # test left open, would fail.
    gc.collect()
    requests_mock.get(
        "https://example.com/v1/boxes/1/",
        text='{"id": 1, "contents": ' + _nested(depth) + "}",
    )

    with pytest.raises(LimitExceeded, match="max_json_depth"):
        _ = Box(id=1).contents


def test_json_within_depth_is_read(requests_mock: Any) -> None:
    """JSON as deep as the limit allows reads as usual."""
    requests_mock.get(
        "https://example.com/v1/boxes/1/",
        text='{"id": 1, "contents": ' + _nested(127) + "}",
    )

    assert Box(id=1).id == 1
    assert Box(id=1).contents is not None


_JSON_TREES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=3),
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(st.text(max_size=3), children, max_size=4)
    ),
    max_leaves=20,
)


def _expected_depth(value: Any) -> int:
    """Return the nesting depth of a JSON value by its recursive definition.

    Args:
        value: Decoded JSON value.

    Returns:
        0 for a scalar, and one more than the deepest child for an array or
        object, so 1 for an empty one.
    """
    if isinstance(value, dict):
        children = list(value.values())
    elif isinstance(value, list):
        children = value
    else:
        return 0
    return 1 + max(map(_expected_depth, children), default=0)


def _json_response(value: Any) -> requests.Response:
    """Return a response whose body is the JSON text of a value.

    Args:
        value: Value to encode.

    Returns:
        A successful response.
    """
    resp = requests.Response()
    resp.status_code = 200
    resp.url = "https://example.com/v1/values/"
    resp.request = requests.Request("GET", resp.url).prepare()
    resp._content = json.dumps(value).encode()
    return resp


@given(value=_JSON_TREES)
def test_json_depth_limit_is_exact_for_any_json(value: Any) -> None:
    """A limit equal to a value's depth accepts it, and one less refuses it.

    Args:
        value: Decoded JSON of any shape.
    """
    depth = _expected_depth(value)
    api = API("https://example.com/v1/")
    api.max_json_depth = depth

    assert api.json(_json_response(value)) == value

    if depth >= 1:
        api.max_json_depth = depth - 1
        with pytest.raises(LimitExceeded, match="max_json_depth"):
            api.json(_json_response(value))


def test_endless_pages_raise(requests_mock: Any) -> None:
    """A server that links new, empty pages without end is stopped."""
    api = API("https://example.com/v1/")
    api.max_pages = 5

    def page(request: Any, context: Any) -> dict[str, Any]:
        number = int(request.qs["page"][0])
        return {"next": f"/v1/items/?page={number + 1}", "results": []}

    requests_mock.get("https://example.com/v1/items/", json=page)

    with pytest.raises(LimitExceeded, match="max_pages"):
        list(
            follow_next_links(
                api, {"next": "/v1/items/?page=2", "results": []}
            )
        )

    assert requests_mock.call_count == 4


def test_too_many_items_raise(requests_mock: Any) -> None:
    """A traversal stops before yielding more than ``max_items`` items."""
    api = API("https://example.com/v1/")
    api.max_items = 3
    requests_mock.get(
        "https://example.com/v1/items/",
        json=[{"id": 3}, {"id": 4}],
        headers={"Link": '</v1/items/?page=3>; rel="next"'},
    )
    first = requests.get("https://example.com/v1/items/", timeout=1)

    items = follow_link_headers(api, first)

    assert [next(items), next(items)] == [{"id": 3}, {"id": 4}]
    with pytest.raises(LimitExceeded, match="max_items"):
        next(items)


def test_digest_challenge_body_obeys_the_size_limit(
    local_server: Callable[[Any], str],
) -> None:
    """A 401 challenge larger than ``max_response_bytes`` raises.

    ``HTTPDigestAuth`` reads the challenge's body in a response hook, so the
    adapter must bound it first.
    """
    api = API(local_server(lambda h: _digest_challenge(h, b"x" * 5000)))
    api.session.auth = requests.auth.HTTPDigestAuth("user", "dummy")
    api.max_response_bytes = 1000

    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/x")


def test_digest_challenge_within_the_limit_is_answered(
    local_server: Callable[[Any], str],
) -> None:
    """A challenge within the limits is answered as usual."""
    api = API(local_server(lambda h: _digest_challenge(h, b"x" * 100)))
    api.session.auth = requests.auth.HTTPDigestAuth("user", "dummy")
    api.max_response_bytes = 1000

    resp = api.get("/x")

    assert resp.status_code == 200
    assert resp.history[0].content == b"x" * 100


def test_challenge_and_final_bodies_share_the_size_limit(
    local_server: Callable[[Any], str],
) -> None:
    """A challenge's body counts with the final body against the limit."""

    def handle(handler: Any) -> None:
        if "Authorization" in handler.headers:
            handler.send_response(200)
            handler.send_header("Content-Length", "60")
            handler.end_headers()
            handler.wfile.write(b"x" * 60)
        else:
            _digest_challenge(handler, b"x" * 60)

    api = API(local_server(handle))
    api.session.auth = requests.auth.HTTPDigestAuth("user", "dummy")
    api.max_response_bytes = 100

    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/x")

    api.max_response_bytes = 120
    assert api.get("/x").content == b"x" * 60


def test_streamed_success_is_left_unread_by_the_adapter(
    local_server: Callable[[Any], str],
) -> None:
    """A successful response that the caller streams is not read early."""

    def ok(handler: Any) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "500")
        handler.end_headers()
        handler.wfile.write(b"x" * 500)

    api = API(local_server(ok))
    api.max_response_bytes = 10

    with api.get("/x", stream=True) as resp:
        assert resp.raw.read() == b"x" * 500


def test_unfollowed_streamed_redirect_body_obeys_the_size_limit(
    local_server: Callable[[Any], str],
) -> None:
    """Requests reads an unfollowed redirect's body, so the limit applies."""
    api = API(local_server(lambda h: _redirect(h, b"x" * 5000)))
    api.max_response_bytes = 1000

    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/x", stream=True, allow_redirects=False)


def test_unfollowed_streamed_redirect_within_the_limit_is_returned(
    local_server: Callable[[Any], str],
) -> None:
    """A small unfollowed redirect comes back with its body read."""
    api = API(local_server(lambda h: _redirect(h, b"x" * 100)))
    api.max_response_bytes = 1000

    resp = api.get("/x", stream=True, allow_redirects=False)

    assert resp.status_code == 302
    assert resp.content == b"x" * 100


@pytest.mark.parametrize("compress", [False, True])
def test_chunked_body_is_limited_after_decoding(
    local_server: Callable[[Any], str], compress: bool
) -> None:
    """A chunked or compressed body counts its decoded size.

    Args:
        compress: Whether the body is sent gzip-compressed.
    """
    body = b"[" + b"0," * 5000 + b"0]"

    def send(handler: Any) -> None:
        data = gzip.compress(body) if compress else body
        handler.protocol_version = "HTTP/1.1"
        handler.send_response(200)
        handler.send_header("Transfer-Encoding", "chunked")
        handler.send_header("Connection", "close")
        if compress:
            handler.send_header("Content-Encoding", "gzip")
        handler.end_headers()
        for start in range(0, len(data), 1000):
            chunk = data[start : start + 1000]
            handler.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
        handler.wfile.write(b"0\r\n\r\n")

    api = API(local_server(send))
    assert len(api.get("/items").json()) == 5001

    api.max_response_bytes = len(body) - 1
    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/items")


def test_retry_after_cannot_outlast_the_request_budget(
    local_server: Callable[[Any], str],
) -> None:
    """Retry sleeps stop at the deadline before another attempt is sent."""
    attempts = []

    def unavailable(handler: Any) -> None:
        attempts.append(handler.path)
        handler.send_response(503)
        handler.send_header("Retry-After", "1")
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    api = API(
        local_server(unavailable),
        max_retries=Retry(total=1, status_forcelist=[503]),
    )
    api.total_timeout = 0.1
    started = time.monotonic()

    with pytest.raises(LimitExceeded, match="total_timeout"):
        api.get("/retry")

    assert time.monotonic() - started < 0.8
    assert attempts == ["/retry"]


@pytest.mark.parametrize("compress", [False, True])
@pytest.mark.parametrize("declared", [False, True])
def test_retried_response_body_obeys_the_size_limit(
    local_server: Callable[[Any], str], compress: bool, declared: bool
) -> None:
    """An intermediate failure is bounded before urllib3 drains its body.

    Args:
        compress: Whether the body is gzip-compressed.
        declared: Whether the response declares its encoded length.
    """
    attempts = []

    def unavailable(handler: Any) -> None:
        attempts.append(handler.path)
        body = gzip.compress(b"x" * 200) if compress else b"x" * 200
        handler.send_response(503)
        if declared:
            handler.send_header("Content-Length", str(len(body)))
        if compress:
            handler.send_header("Content-Encoding", "gzip")
        handler.end_headers()
        handler.wfile.write(body)

    api = API(
        local_server(unavailable),
        max_retries=Retry(total=1, status_forcelist=[503]),
    )
    api.max_response_bytes = 100

    with pytest.raises(LimitExceeded, match="max_response_bytes"):
        api.get("/retry")

    assert attempts == ["/retry"]


def test_discarded_retry_bodies_do_not_count_against_the_size_limit(
    local_server: Callable[[Any], str],
) -> None:
    """The bodies of attempts that a retry discards are not held.

    Two failed attempts and the final response each have a body of 80 bytes,
    which total more than the limit of 100, but the request holds only the
    final body.
    """
    attempts = []

    def handle(handler: Any) -> None:
        attempts.append(handler.path)
        handler.send_response(503 if len(attempts) < 3 else 200)
        handler.send_header("Content-Length", "80")
        handler.end_headers()
        handler.wfile.write(b"x" * 80)

    api = API(
        local_server(handle),
        max_retries=Retry(total=3, status_forcelist=[503]),
    )
    api.max_response_bytes = 100

    resp = api.get("/retry")

    assert resp.status_code == 200
    assert resp.content == b"x" * 80
    assert len(attempts) == 3


@pytest.mark.parametrize(
    ("method", "status"), [("GET", 204), ("GET", 304), ("HEAD", 200)]
)
def test_response_without_a_body_may_declare_a_length_over_the_limit(
    local_server: Callable[[Any], str], method: str, status: int
) -> None:
    """A 204, a 304, or a ``HEAD`` response has no body, so its length is free.

    Such a response may carry the ``Content-Length`` of the entity that it
    describes.

    Args:
        method: Request method.
        status: Status code of the response.
    """

    def handle(handler: Any) -> None:
        handler.send_response(status)
        handler.send_header("Content-Length", "1000")
        handler.end_headers()

    base_url = local_server(handle)
    api = API(base_url)
    api.max_response_bytes = 100

    send = api.session.head if method == "HEAD" else api.session.get
    resp = api._send(method, send, "/x")

    assert resp.status_code == status
    assert resp.content == b""


def test_a_head_that_a_session_hook_sends_may_declare_a_length_over_the_limit(
    local_server: Callable[[Any], str],
) -> None:
    """A hook that learns the size of a download is not refused for it.

    The adapter bounds every response that it reads while a request of the API
    is in flight, and the response to a ``HEAD`` request declares the length of
    the entity that it describes, which has no body here.
    """

    def handle(handler: Any) -> None:
        if handler.command == "HEAD":
            handler.send_response(200)
            handler.send_header("Content-Length", "1000")
            handler.end_headers()
            return
        body = b"{}"
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    base_url = local_server(handle)
    api = API(base_url)
    api.max_response_bytes = 100
    sizes: list[str] = []

    def learn_size(resp: Any, **kwargs: Any) -> Any:
        """Ask for the size of a download from a response hook."""
        if resp.request.method == "GET":
            sizes.append(
                api.session.head(base_url + "big").headers["Content-Length"]
            )
        return resp

    api.session.hooks["response"].append(learn_size)

    assert api.get("/item").status_code == 200
    assert sizes == ["1000"]


def test_exhausted_retry_can_return_its_error_body(
    local_server: Callable[[Any], str],
) -> None:
    """Disabling retry exhaustion errors preserves the final API error data."""
    from eazyrest import APIError

    def unavailable(handler: Any) -> None:
        body = b'{"detail":"try later"}'
        handler.send_response(503)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    api = API(
        local_server(unavailable),
        max_retries=Retry(
            total=1, status_forcelist=[503], raise_on_status=False
        ),
    )

    with pytest.raises(APIError) as info:
        api.get("/retry")

    assert info.value.data == {"detail": "try later"}


def test_retry_backoff_cannot_outlast_the_request_budget(
    local_server: Callable[[Any], str],
) -> None:
    """Exponential backoff stops before the next attempt at the deadline."""
    attempts = []

    def unavailable(handler: Any) -> None:
        attempts.append(handler.path)
        handler.send_response(503)
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    api = API(
        local_server(unavailable),
        max_retries=Retry(total=3, status_forcelist=[503], backoff_factor=1),
    )
    api.total_timeout = 0.1

    with pytest.raises(LimitExceeded, match="total_timeout"):
        api.get("/retry")

    assert attempts == ["/retry", "/retry"]
