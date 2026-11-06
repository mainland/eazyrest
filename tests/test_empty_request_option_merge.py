"""Check how direct requests combine request options."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from eazyrest import API
from eazyrest.api import _merge_request_options

Merge = Callable[[Any, dict[str, Any], dict[str, Any]], Any]


@pytest.mark.parametrize("option", ["auth", "cookies", "timeout", "verify"])
@pytest.mark.parametrize(
    "value", [{}, [], {"a": "b"}, ["a"], 3], ids=lambda v: repr(v)
)
def test_an_option_that_does_not_merge_is_replaced_by_any_value(
    option: str, value: Any
) -> None:
    """Only ``None`` is absent. Another value takes the place of the base's."""
    merged = _merge_request_options({option: "base"}, {option: value})

    assert merged[option] == value
    assert _merge_request_options({option: "base"}, {option: None}) == {
        option: "base"
    }


# `None` for an option is absent at every entry point, whether or not anything
# lies under it. The API below has its own timeout and a session header, so
# that the settings under a request can be seen.
SBASE = "https://absent-option.example/v1/"
SERVER = API(SBASE)
SERVER.timeout = 1.25
SERVER.session.headers["X-Session"] = "s"
RAN: list[str] = []


def _ran(resp: Any, **kwargs: Any) -> None:
    """Response hook that records that it ran."""
    RAN.append("ran")


@pytest.fixture
def server(requests_mock: Any) -> Any:
    """Register the endpoints exercised by the client and its views."""
    requests_mock.get(SBASE + "items/", json=[])
    for method in ("get", "put", "patch", "post", "delete"):
        requests_mock.register_uri(method, SBASE + "items/1/", json={})
    return requests_mock


def _direct_method(method: str) -> Merge:
    def send(mock: Any, lower: dict[str, Any], top: dict[str, Any]) -> Any:
        assert not lower
        getattr(SERVER, method)(SBASE + "items/1/", **top)
        return mock.last_request

    return send


# Entry points with only the API's own settings under the request.
DIRECT: dict[str, Merge] = {
    f"the API's {method}()": _direct_method(method)
    for method in ("get", "post", "put", "patch", "delete")
}

ENTRY_POINTS = {**DIRECT}

# An option, a value for it under a request, and what the request shows of it.
LOWER_OPTIONS: dict[str, dict[str, Any]] = {
    "headers": {"headers": {"X-Base": "b"}},
    "hooks": {"hooks": {"response": [_ran]}},
    "auth": {"auth": ("user", "dummy")},
    "cookies": {"cookies": {"base": "b"}},
    "timeout": {"timeout": 5},
}


def _outcome(
    mock: Any,
    run: Merge,
    lower: dict[str, Any],
    top: dict[str, Any],
) -> dict[str, Any]:
    """Return what a request shows of the options that it was sent with."""
    RAN.clear()
    request = run(mock, lower, top)
    return {
        "timeout": request.timeout,
        "authorization": request.headers.get("Authorization") is not None,
        "cookie": request.headers.get("Cookie"),
        "x-base": request.headers.get("X-Base"),
        "hook": bool(RAN),
    }


OMITTED = {
    "timeout": 1.25,
    "authorization": False,
    "cookie": None,
    "x-base": None,
    "hook": False,
}


@pytest.mark.parametrize("run", ENTRY_POINTS.values(), ids=ENTRY_POINTS)
@pytest.mark.parametrize("option", LOWER_OPTIONS)
def test_none_with_nothing_under_it_is_the_option_omitted(
    server: Any, run: Merge, option: str
) -> None:
    """The API's own timeout applies, and no option is sent as ``None``."""
    assert _outcome(server, run, {}, {option: None}) == OMITTED


def test_a_merge_leaves_out_every_option_that_is_none() -> None:
    """``None`` is absent in either argument, and the result holds none."""
    assert _merge_request_options({"timeout": None}, {}) == {}
    assert _merge_request_options({}, {"allow_redirects": None}) == {}
    assert _merge_request_options(
        {"timeout": None, "auth": "a"}, {"timeout": None, "cert": None}
    ) == {"auth": "a"}


@pytest.mark.parametrize("run", ENTRY_POINTS.values(), ids=ENTRY_POINTS)
def test_none_for_verify_leaves_the_sessions_setting_in_force(
    server: Any, monkeypatch: pytest.MonkeyPatch, run: Merge
) -> None:
    """A CA bundle in the environment does not replace the session's."""
    monkeypatch.setattr(SERVER.session, "verify", False)
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/environment/bundle.pem")

    run(server, {}, {"verify": None})

    assert server.last_request.verify is False


@pytest.mark.parametrize("run", ENTRY_POINTS.values(), ids=ENTRY_POINTS)
def test_none_for_proxies_leaves_the_sessions_proxies_in_force(
    server: Any, monkeypatch: pytest.MonkeyPatch, run: Merge
) -> None:
    """A proxy in the environment does not replace the session's."""
    monkeypatch.setitem(SERVER.session.proxies, "https", "http://session:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://environment:2")

    run(server, {}, {"proxies": None})

    assert server.last_request.proxies["https"] == "http://session:1"
