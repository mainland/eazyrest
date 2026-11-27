"""Check how direct requests and scoped clients combine request options."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from textwrap import dedent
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


UNMERGEABLE = {
    "headers as a list of pairs": ("headers", [("X-Top", "t")]),
    "headers as an empty list": ("headers", []),
    "headers as a string": ("headers", "X-Top: t"),
    "hooks as an empty list": ("hooks", []),
    "hooks as a list of hooks": ("hooks", [_noop]),
    "hooks as a callable": ("hooks", _noop),
}

# Exercise a base with and without the option being merged.
BASES = {
    "a base that has the option": {
        "headers": {"X-Base": "b"},
        "hooks": {"response": [_noop]},
    },
    "a base that has no option": {"timeout": 7},
}


@pytest.mark.parametrize("merge", MERGES.values(), ids=MERGES)
@pytest.mark.parametrize("base", BASES.values(), ids=BASES)
@pytest.mark.parametrize(
    ("name", "value"), UNMERGEABLE.values(), ids=UNMERGEABLE
)
def test_a_value_that_cannot_merge_raises_a_type_error_that_names_the_option(
    requests_mock: Any,
    merge: Merge,
    base: dict[str, Any],
    name: str,
    value: Any,
) -> None:
    """The refusal is the same whether or not the options under it have it."""
    with pytest.raises(TypeError, match=rf"The {name} request option"):
        merge(requests_mock, base, {name: value})
    assert not requests_mock.called


@pytest.mark.parametrize("name", ["headers", "hooks"])
@pytest.mark.parametrize("value", [[], [("X", "y")]], ids=["empty", "pairs"])
def test_the_base_of_a_merge_is_checked_too(name: str, value: Any) -> None:
    """A value that cannot merge is refused on either side."""
    with pytest.raises(TypeError, match=rf"The {name} request option"):
        _merge_request_options({name: value}, {})
    with pytest.raises(TypeError, match=rf"The {name} request option"):
        _merge_request_options({}, {name: value})


def test_a_view_refuses_options_that_cannot_merge_when_it_is_made() -> None:
    """No request is needed to find the option that cannot be merged."""
    with pytest.raises(TypeError, match=r"The hooks request option"):
        api._scoped({"hooks": []})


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


@pytest.mark.parametrize("method", ["get", "post", "put", "patch", "delete"])
@pytest.mark.parametrize(
    ("name", "value"), UNMERGEABLE.values(), ids=UNMERGEABLE
)
def test_a_request_without_a_view_refuses_a_value_that_cannot_merge(
    requests_mock: Any, method: str, name: str, value: Any
) -> None:
    """A client's own request raises the error that a view's does."""
    with pytest.raises(TypeError, match=rf"The {name} request option"):
        getattr(api, method)(URL, **{name: value})
    assert not requests_mock.called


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
    """Serve the model's collection, object, and writes without a redirect."""
    item = {"id": 1, "text": "a"}
    requests_mock.get(SBASE + "items/", json=[item])
    requests_mock.post(SBASE + "items/", json=item)
    for method in ("get", "put", "patch", "post"):
        requests_mock.register_uri(method, SBASE + "items/1/", json=item)
    requests_mock.delete(SBASE + "items/1/", status_code=204)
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


@pytest.mark.parametrize("wrapped", [False, True], ids=["stock", "wrapped"])
def test_request_options_are_independent_of_the_method_at_import(
    wrapped: bool,
) -> None:
    """A wrapper at import cannot drop the timeout or an invalid keyword."""
    script = dedent("""\
        import sys
        from contextlib import nullcontext
        from unittest.mock import patch

        import pytest
        import requests
        from requests_mock import Mocker

        stock = requests.Session.request

        def forward(self, *args, **kwargs):
            return stock(self, *args, **kwargs)

        wrapped = sys.argv[1] == "True"
        method = patch.object(requests.Session, "request", forward)
        with method if wrapped else nullcontext():
            from eazyrest import API

        url = "https://request-option.example/items/"
        api = API(url)
        api.timeout = 3.5
        with Mocker() as mock:
            mock.get(url, json=[])
            mock.post(url, status_code=201)
            api.get(url, timeout=None)
            assert mock.last_request.timeout == 3.5

            with pytest.raises(TypeError, match="unexpected keyword argument"):
                api.post(url, json={"id": 1}, kwargs=None)
            assert mock.call_count == 1
        """)
    subprocess.run(
        [sys.executable, "-c", script, str(wrapped)], check=True, timeout=30
    )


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


@pytest.mark.parametrize("scoped", [False, True], ids=["direct", "scoped"])
def test_private_parameter_names_reach_a_custom_sender(
    server: Any, monkeypatch: pytest.MonkeyPatch, scoped: bool
) -> None:
    """Transport helper arguments do not capture sender keywords."""
    client = _view({"timeout": 4}) if scoped else SERVER
    stock_post = SERVER.session.post
    options: list[tuple[Any, Any]] = []

    def post(uri: str, *, send: Any, method: Any, **kwargs: Any) -> Any:
        options.append((send, method))
        return stock_post(uri, **kwargs)

    with pytest.raises(TypeError, match="unexpected keyword argument 'send'"):
        client.post(SBASE + "items/", send=None)
    assert not server.called

    monkeypatch.setattr(SERVER.session, "post", post)
    client.post(SBASE + "items/", send=None, method="extension")

    assert server.call_count == 1
    assert options == [(None, "extension")]
