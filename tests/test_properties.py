"""Hypothesis properties of the request limits.

The example-based tests check chosen cases of these contracts. The properties
here check them over generated values.
"""

from __future__ import annotations

import http.server
import threading
import time
import typing
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin

import pytest
import requests
import requests_mock
from hypothesis import given, settings
from hypothesis import strategies as st
from urllib3.util import Retry

from eazyrest import (
    API,
    LimitExceeded,
    PaginationError,
    follow_link_headers,
    follow_next_links,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


_PAGES_ORIGIN = "https://pages.example"
_OTHER_ORIGIN = "https://elsewhere.example"


def _page_url(origin: str, index: int) -> str:
    """Return the URL of a page of the generated collection.

    Args:
        origin: Scheme and host that serve the page.
        index: Number of the page.

    Returns:
        Absolute URL of the page.
    """
    return f"{origin}/pages/?page={index}"


class _PageGraph(typing.NamedTuple):
    """A generated collection, and the limits it is read under."""

    sizes: list[int]
    """Number of items on each page."""
    links: list[tuple[str, int]]
    """Each page's next link, as its kind and the page it names."""
    allow_other_origins: bool
    max_pages: int | None
    max_items: int | None


@st.composite
def _page_graphs(draw: st.DrawFn) -> _PageGraph:
    """Draw a collection of up to six linked pages and the traversal limits.

    A next link is absolute, a path, a query, on another origin, empty, or
    absent. It can name any page, including one already read.

    Args:
        draw: Hypothesis draw function.

    Returns:
        The collection and limits.
    """
    count = draw(st.integers(1, 6))
    targets = st.integers(0, count - 1)
    links = st.one_of(
        st.tuples(
            st.sampled_from(["absolute", "path", "query", "other"]), targets
        ),
        st.tuples(st.sampled_from(["empty", "absent"]), st.just(0)),
    )
    return _PageGraph(
        sizes=draw(
            st.lists(st.integers(0, 3), min_size=count, max_size=count)
        ),
        links=draw(st.lists(links, min_size=count, max_size=count)),
        allow_other_origins=draw(st.booleans()),
        max_pages=draw(st.none() | st.integers(1, 6)),
        max_items=draw(st.none() | st.integers(0, 10)),
    )


def _link_text(kind: str, target: int) -> str | None:
    """Return a next link as a page holds it.

    Args:
        kind: Kind of link, as ``_page_graphs()`` draws it.
        target: Number of the page that the link names.

    Returns:
        The link's text, or ``None`` for an absent link.
    """
    texts = {
        "absolute": _page_url(_PAGES_ORIGIN, target),
        "path": f"/pages/?page={target}",
        "query": f"?page={target}",
        "other": _page_url(_OTHER_ORIGIN, target),
        "empty": "",
    }
    return texts.get(kind)


def _page_items(index: int, size: int) -> list[str]:
    """Return the items of a page.

    Args:
        index: Number of the page.
        size: Number of items on it.

    Returns:
        Items that name their page and position.
    """
    return [f"{index}.{position}" for position in range(size)]


def _expected_traversal(
    graph: _PageGraph,
) -> tuple[list[str], type[Exception] | None]:
    """Predict what a traversal of a generated collection yields.

    A page's items count against ``max_items`` before any is yielded. A next
    link is followed only if it names no page already read, has the API's
    origin unless other origins are allowed, and stays within ``max_pages``,
    checked in that order.

    Args:
        graph: Generated collection and limits.

    Returns:
        The items yielded, and the error that ends the traversal, if any.
    """
    url = _page_url(_PAGES_ORIGIN, 0)
    read = {url}
    pages = 1
    items: list[str] = []
    index = 0
    while True:
        page_items = _page_items(index, graph.sizes[index])
        if (
            graph.max_items is not None
            and len(items) + len(page_items) > graph.max_items
        ):
            return items, LimitExceeded
        items.extend(page_items)
        text = _link_text(*graph.links[index])
        if not text:
            return items, None
        url = urljoin(url, text)
        if url in read:
            return items, PaginationError
        if not graph.allow_other_origins and not url.startswith(
            f"{_PAGES_ORIGIN}/"
        ):
            return items, PaginationError
        if graph.max_pages is not None and pages >= graph.max_pages:
            return items, LimitExceeded
        pages += 1
        read.add(url)
        index = graph.links[index][1]


def _serve_pages(
    mock: requests_mock.Mocker, graph: _PageGraph, *, link_headers: bool
) -> None:
    """Serve every page of a collection from both origins.

    Args:
        mock: Mocker to register the pages with.
        graph: Generated collection.
        link_headers: Whether pages are JSON lists whose Link header names the
            next page, rather than mappings with ``results`` and ``next``.
    """
    for index, size in enumerate(graph.sizes):
        items = _page_items(index, size)
        text = _link_text(*graph.links[index])
        for origin in (_PAGES_ORIGIN, _OTHER_ORIGIN):
            url = _page_url(origin, index)
            if link_headers:
                headers = (
                    {} if text is None else {"Link": f'<{text}>; rel="next"'}
                )
                mock.get(url, json=items, headers=headers, complete_qs=True)
            else:
                body: dict[str, Any] = {"results": items}
                if text is not None:
                    body["next"] = text
                mock.get(url, json=body, complete_qs=True)


@settings(max_examples=150)
@given(graph=_page_graphs(), link_headers=st.booleans())
def test_traversal_follows_only_allowed_pages(
    graph: _PageGraph, link_headers: bool
) -> None:
    """A traversal yields exactly the pages that its limits allow.

    Generated collections link pages in chains and cycles, by absolute, path,
    and query links, and to another origin. Every traversal yields the items
    that the oracle predicts and ends as it predicts: after the last page,
    with ``PaginationError`` for a page already read or another origin, or
    with ``LimitExceeded`` for too many pages or items. No request reaches
    another origin unless other origins are allowed.

    Args:
        graph: Generated collection and limits.
        link_headers: Whether to read Link headers with
            ``follow_link_headers()`` rather than ``next`` members with
            ``follow_next_links()``.
    """
    api = API(f"{_PAGES_ORIGIN}/")
    api.max_pages = graph.max_pages
    api.max_items = graph.max_items
    first = _page_url(_PAGES_ORIGIN, 0)
    yielded: list[str] = []
    error: type[Exception] | None = None

    with requests_mock.Mocker() as mock:
        _serve_pages(mock, graph, link_headers=link_headers)
        if link_headers:
            items = follow_link_headers(
                api,
                api.get(first),
                allow_other_origins=graph.allow_other_origins,
            )
        else:
            items = follow_next_links(
                api,
                api.json(api.get(first)),
                url=first,
                allow_other_origins=graph.allow_other_origins,
            )
        try:
            yielded.extend(items)
        except (PaginationError, LimitExceeded) as err:
            error = type(err)
        requested = [request.url for request in mock.request_history]

    assert (yielded, error) == _expected_traversal(graph)
    if not graph.allow_other_origins:
        assert all(url.startswith(f"{_PAGES_ORIGIN}/") for url in requested)


class _Unavailable:
    """Settings of the local server that answers 503 before it succeeds."""

    def __init__(self) -> None:
        """Start with a server that succeeds at once."""
        self.failures = 0
        """Number of attempts answered with 503 before one succeeds."""
        self.retry_after = 0
        """Retry-After of each 503 in seconds, or 0 for none."""
        self.attempts = 0
        """Number of attempts received."""


@pytest.fixture(scope="module")
def unavailable_server() -> Iterator[tuple[str, _Unavailable]]:
    """Serve a local server whose first attempts fail, as each test sets.

    urllib3 retries below requests' transport adapters, where requests_mock
    replaces them, so retries need a real server.

    Yields:
        The server's base URL, and its settings.
    """
    settings_ = _Unavailable()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            settings_.attempts += 1
            if settings_.attempts <= settings_.failures:
                self.send_response(503)
                if settings_.retry_after:
                    self.send_header("Retry-After", str(settings_.retry_after))
            else:
                self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    ).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/", settings_
    server.shutdown()
    server.server_close()


def _planned_sleeps(
    failures: int, retry_after: int, total: int, backoff: float
) -> list[float]:
    """Return how long urllib3 sleeps before each retry it makes.

    A positive Retry-After is slept as given. Otherwise the first retry
    follows at once, and retry ``k`` after ``backoff * 2 ** (k - 1)`` seconds.

    Args:
        failures: Number of attempts answered with 503.
        retry_after: Retry-After of each 503 in seconds, or 0 for none.
        total: Number of retries allowed.
        backoff: Backoff factor.

    Returns:
        The sleep before each retry, in order.
    """
    return [
        float(retry_after)
        if retry_after
        else (0.0 if k == 1 else backoff * 2 ** (k - 1))
        for k in range(1, min(failures, total) + 1)
    ]


# Slack for the time a local request and the checks themselves take.
_TIME_SLACK = 0.25


@settings(max_examples=10, deadline=None)
@given(
    failures=st.integers(0, 2),
    retry_after=st.integers(0, 2),
    total=st.integers(0, 3),
    backoff=st.sampled_from([0.0, 0.5, 1.0]),
    budget=st.floats(0.05, 0.2),
)
def test_retries_stay_within_the_request_budget(
    unavailable_server: tuple[str, _Unavailable],
    failures: int,
    retry_after: int,
    total: int,
    backoff: float,
    budget: float,
) -> None:
    """Retries end within the request's total time, however they are spaced.

    An API created with ``max_retries`` retries a 503 after the delay that its
    Retry-After or backoff asks for, unless the delay would outlast the
    request's ``total_timeout``. The request succeeds, raises
    ``RetryError`` once its retries are spent, or raises ``LimitExceeded`` at
    the deadline, and it never sends more than ``total + 1`` attempts.

    Args:
        unavailable_server: Base URL and settings of the local server.
        failures: Number of attempts answered with 503.
        retry_after: Retry-After of each 503 in seconds, or 0 for none.
        total: Number of retries allowed.
        backoff: Backoff factor.
        budget: The API's ``total_timeout``.
    """
    base, server = unavailable_server
    server.failures, server.retry_after, server.attempts = (
        failures,
        retry_after,
        0,
    )
    api = API(
        base,
        max_retries=Retry(
            total=total, status_forcelist=[503], backoff_factor=backoff
        ),
    )
    api.total_timeout = budget
    api.timeout = 1.0
    planned = sum(_planned_sleeps(failures, retry_after, total, backoff))
    without_limit: type[Exception] | None = (
        requests.exceptions.RetryError if failures > total else None
    )

    started = time.monotonic()
    outcome: type[Exception] | None = None
    try:
        api.get("/retry").close()
    except (requests.exceptions.RetryError, LimitExceeded) as err:
        outcome = type(err)
    elapsed = time.monotonic() - started

    assert elapsed <= budget + _TIME_SLACK
    assert server.attempts <= total + 1
    if planned > budget + _TIME_SLACK:
        assert outcome is LimitExceeded
    # A response can consume the budget even when the retry sleeps are short.
    if outcome is LimitExceeded:
        assert elapsed >= budget
    else:
        assert outcome is without_limit
        assert server.attempts == min(failures, total) + 1
