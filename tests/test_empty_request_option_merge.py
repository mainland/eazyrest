"""Check how direct requests and scoped clients combine request options."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from eazyrest import API
from eazyrest.api import _merge_request_options

BASE = "https://option-merge.example/v1/"
URL = BASE + "notes/1/"
api = API(BASE)


Merge = Callable[[Any, dict[str, Any], dict[str, Any]], Any]


def _request_over_view(
    requests_mock: Any, base: dict[str, Any], top: dict[str, Any]
) -> Any:
    """Send a request with ``top`` through a view with ``base``."""
    mocked = requests_mock.get(URL, json={})
    api._scoped(base).get(URL, **top)
    return mocked.last_request


def _view_of_a_view(
    requests_mock: Any, base: dict[str, Any], top: dict[str, Any]
) -> Any:
    """Send a request through a view of a view, with ``top`` on the inner."""
    mocked = requests_mock.get(URL, json={})
    api._scoped(base)._scoped(top).get(URL)
    return mocked.last_request


MERGES: dict[str, Merge] = {
    "a request over a view": _request_over_view,
    "a view of a view": _view_of_a_view,
}


def _noop(resp: Any, **kwargs: Any) -> None:
    """Response hook that does nothing."""


# An option and a value under it, so that None over the value can be seen to
# leave the request as it was.
ABSENT_OPTIONS: dict[str, dict[str, Any]] = {
    "headers": {"headers": {"X-Base": "b"}},
    "hooks": {"hooks": {"response": [_noop]}},
    "auth": {"auth": ("user", "dummy")},
    "cookies": {"cookies": {"base": "b"}},
    "timeout": {"timeout": 5},
}


@pytest.mark.parametrize("merge", MERGES.values(), ids=MERGES)
@pytest.mark.parametrize("option", ABSENT_OPTIONS)
def test_none_for_any_option_leaves_the_options_under_it_in_force(
    requests_mock: Any, merge: Merge, option: str
) -> None:
    """The request that carries ``None`` is the one that carries nothing."""
    base = ABSENT_OPTIONS[option]
    with_none = merge(requests_mock, base, {option: None})
    without = merge(requests_mock, base, {})

    assert with_none.headers == without.headers
    assert with_none.timeout == without.timeout
    assert with_none.timeout is not None or option != "timeout"
    assert option != "auth" or "Authorization" in with_none.headers
    assert option != "cookies" or "base=b" in with_none.headers["Cookie"]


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


def _view(lower: dict[str, Any]) -> Any:
    """Return the API with ``lower`` as the options of a view over it."""
    return SERVER._scoped(lower)


def _view_method(method: str) -> Merge:
    def send(mock: Any, lower: dict[str, Any], top: dict[str, Any]) -> Any:
        getattr(_view(lower), method)(SBASE + "items/1/", **top)
        return mock.last_request

    return send


def _view_of_view(
    mock: Any, lower: dict[str, Any], top: dict[str, Any]
) -> Any:
    _view(lower)._scoped(top).get(SBASE + "items/")
    return mock.last_request


def _direct_method(method: str) -> Merge:
    def send(mock: Any, lower: dict[str, Any], top: dict[str, Any]) -> Any:
        assert not lower
        getattr(SERVER, method)(SBASE + "items/1/", **top)
        return mock.last_request

    return send


# Entry points that send options laid over options under them.
LAYERED: dict[str, Merge] = {
    "a view's get()": _view_method("get"),
    "a view's post()": _view_method("post"),
    "a view's put()": _view_method("put"),
    "a view's patch()": _view_method("patch"),
    "a view's delete()": _view_method("delete"),
    "a view of a view": _view_of_view,
}

# Entry points with only the API's own settings under the request.
DIRECT: dict[str, Merge] = {
    f"the API's {method}()": _direct_method(method)
    for method in ("get", "post", "put", "patch", "delete")
}

ENTRY_POINTS = {**LAYERED, **DIRECT}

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


@pytest.mark.parametrize("run", LAYERED.values(), ids=LAYERED)
@pytest.mark.parametrize("option", LOWER_OPTIONS)
@pytest.mark.parametrize("both", [False, True], ids=["lower", "both"])
def test_none_under_an_option_is_the_option_omitted(
    server: Any, run: Merge, option: str, both: bool
) -> None:
    """A lower ``None`` is absent too, so the API's own timeout applies."""
    top = {option: None} if both else {}
    assert _outcome(server, run, {option: None}, top) == OMITTED


@pytest.mark.parametrize("run", LAYERED.values(), ids=LAYERED)
@pytest.mark.parametrize("option", LOWER_OPTIONS)
def test_none_over_a_value_keeps_the_value(
    server: Any, run: Merge, option: str
) -> None:
    """The request that carries ``None`` carries the value under it."""
    lower = LOWER_OPTIONS[option]
    seen = _outcome(server, run, lower, {option: None})

    assert seen == _outcome(server, run, lower, {})
    assert seen != OMITTED


def test_a_merge_leaves_out_every_option_that_is_none() -> None:
    """``None`` is absent in either argument, and the result holds none."""
    assert _merge_request_options({"timeout": None}, {}) == {}
    assert _merge_request_options({}, {"allow_redirects": None}) == {}
    assert _merge_request_options(
        {"timeout": None, "auth": "a"}, {"timeout": None, "cert": None}
    ) == {"auth": "a"}


@pytest.mark.parametrize("view", [False, True], ids=["direct", "view"])
def test_an_unknown_option_set_to_none_refuses_a_write_before_sending(
    requests_mock: Any, view: bool
) -> None:
    """An invalid keyword still reaches requests for its refusal."""
    url = SBASE + "items/"
    requests_mock.post(url, status_code=201)
    client = _view({}) if view else SERVER

    with pytest.raises(TypeError, match="unexpected keyword argument"):
        client.post(url, json={"id": 1}, not_a_request_option=None)

    assert not requests_mock.called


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
