"""Request options on a client and on a view of it."""

import copy
import pickle
from collections.abc import Callable
from typing import Any, cast

import pytest
import requests

from eazyrest import API, JSONObject
from eazyrest.api import _ScopedAPI


def test_scoped_client_sends_its_options_with_every_request(
    requests_mock: Any,
) -> None:
    """A request-scoped view adds its options, and a call's own options win."""
    api = API("https://example.com/v1/")
    get = requests_mock.get("https://example.com/v1/items/", json=[])
    scoped = api._scoped(
        {"headers": {"X-Tenant": "a", "Accept": "text/plain"}, "timeout": 3}
    )

    scoped.get("/items/", headers={"accept": "application/json"})

    headers = get.last_request.headers
    assert headers["X-Tenant"] == "a"
    assert headers["Accept"] == "application/json"
    assert get.last_request.timeout == 3

    api.get("/items/")

    assert "X-Tenant" not in get.last_request.headers
    assert get.last_request.timeout == api.timeout


def test_scoped_client_shares_its_session() -> None:
    """The view shares the session and leaves the API's options alone."""
    api = API("https://example.com/v1/")

    scoped = api._scoped({"headers": {"X-Tenant": "a"}})

    assert scoped.session is api.session
    assert api._scoped({})._scoped({"timeout": 1})._request_options == {
        "timeout": 1
    }


def test_nested_scopes_merge_their_options_over_one_api(
    requests_mock: Any,
) -> None:
    """A view of a view sends both option sets through the one API."""
    api = API("https://example.com/v1/")
    get = requests_mock.get("https://example.com/v1/items/", json=[])
    outer = api._scoped({"headers": {"X-A": "1", "X-B": "1"}, "timeout": 3})

    outer._scoped({"headers": {"X-B": "2"}}).get("/items/")

    headers = get.last_request.headers
    assert (headers["X-A"], headers["X-B"]) == ("1", "2")
    assert get.last_request.timeout == 3
    assert outer._scoped({"timeout": 9})._api is api


def test_scoped_view_sends_every_request_through_the_apis_methods(
    requests_mock: Any,
) -> None:
    """A subclass that overrides a request method sees a scoped request."""

    class Counting(API):
        """An API that counts the requests that reach its methods."""

        calls: tuple[str, ...] = ()
        """The methods so far, kept on the instance."""

        def get(
            self, uri: str, *args: Any, **kwargs: Any
        ) -> requests.Response:
            self.calls += ("get",)
            return super().get(uri, *args, **kwargs)

        def post(
            self, uri: str, *args: Any, **kwargs: Any
        ) -> requests.Response:
            self.calls += ("post",)
            return super().post(uri, *args, **kwargs)

    api = Counting("https://example.com/v1/")
    requests_mock.get("https://example.com/v1/items/", json=[])
    requests_mock.post("https://example.com/v1/items/", json={})
    scoped = api._scoped({"headers": {"X-Tenant": "a"}})

    scoped.get("/items/")
    scoped.post("/items/", json={})

    assert api.calls == ("get", "post")
    assert requests_mock.last_request.headers["X-Tenant"] == "a"


def test_scoped_view_reads_other_attributes_from_the_api() -> None:
    """The view reads the API's attributes, and a subclass's helpers."""

    class Signed(API):
        """An API with a helper of its own."""

        def request_headers(self) -> dict[str, str]:
            return {"X-Signed": "yes"}

    api = Signed("https://example.com/v1/")
    api.timeout = 7
    scoped = api._scoped({"timeout": 1})

    assert scoped.request_headers() == {"X-Signed": "yes"}
    assert scoped.timeout == 7
    assert scoped.base_url == api.base_url
    assert scoped.resolve_url("/items/") == api.resolve_url("/items/")
    assert scoped.max_items == api.max_items
    assert not isinstance(cast(Any, scoped), API)


def test_scoped_view_refuses_assignment() -> None:
    """Assigning an attribute on the view raises, so it never diverges."""
    api = API("https://example.com/v1/")
    scoped = api._scoped({"timeout": 1})

    with pytest.raises(AttributeError, match="cannot assign 'timeout'"):
        scoped.timeout = 2
    with pytest.raises(AttributeError, match="cannot assign 'extra'"):
        scoped.extra = 1
    assert api.timeout != 2


@pytest.mark.parametrize(
    "duplicate",
    [
        copy.copy,
        copy.deepcopy,
        lambda view: pickle.loads(pickle.dumps(view)),
    ],
    ids=["copy", "deepcopy", "pickle"],
)
def test_scoped_view_can_be_copied_and_pickled_with_its_options(
    duplicate: Callable[[Any], Any], requests_mock: Any
) -> None:
    """A duplicate of a view keeps its options and still sends them.

    Args:
        duplicate: Copies the view, or round-trips it through pickle.
    """
    get = requests_mock.get("https://example.com/v1/items/", json=[])
    view = API("https://example.com/v1/")._scoped(
        {"headers": {"X-Tenant": "a"}, "timeout": 3}
    )

    again = duplicate(view)

    assert again is not view
    assert dict(again._request_options) == dict(view._request_options)
    again.get("/items/")
    assert get.last_request.headers["X-Tenant"] == "a"
    assert get.last_request.timeout == 3


def test_scoped_view_without_an_api_raises_attribute_error() -> None:
    """Reading an attribute of a view that has no API does not recurse."""
    bare = _ScopedAPI.__new__(_ScopedAPI)

    with pytest.raises(AttributeError):
        _ = bare.anything


def test_scoped_view_cannot_be_registered_as_an_api() -> None:
    """The registry holds an ``API``, so a view raises ``TypeError``."""

    class Registered(JSONObject):
        pass

    scoped = API("https://example.com/v1/")._scoped({"timeout": 1})

    with pytest.raises(TypeError, match="only through an API"):
        Registered.register_api(scoped)  # type: ignore[arg-type]


@pytest.mark.parametrize("status", [300, 302, 304, 307])
def test_scoped_client_returns_a_redirect_that_it_does_not_follow(
    requests_mock: Any, status: int
) -> None:
    """A scoped client adds its options and nothing else.

    A request that does not follow redirects gets the 3xx back, as it does from
    the client that the scope was made from.

    Args:
        status: Final redirect status.
    """
    api = API("https://example.com/v1/")
    requests_mock.get(
        "https://example.com/v1/items/",
        status_code=status,
        headers={"Location": "/elsewhere/"},
    )

    scoped = api._scoped({"allow_redirects": False}).get("/items/")

    assert scoped.status_code == status
    assert api.get("/items/", allow_redirects=False).status_code == status


def test_none_keeps_the_timeout_on_the_api_or_view(requests_mock: Any) -> None:
    """A request uses the nearest configured timeout."""
    api = API("https://example.com/")
    api.timeout = 3
    get = requests_mock.get("https://example.com/items/", json=[])
    api.get("/items/", timeout=None)
    assert get.last_request.timeout == 3
    api._scoped({"timeout": 2}).get("/items/", timeout=None)
    assert get.last_request.timeout == 2
    api.timeout = None
    api.total_timeout = None
    api.get("/items/")
    assert get.last_request.timeout is None


def test_nested_scopes_combine_response_callbacks(requests_mock: Any) -> None:
    """The outer scope's callbacks run before the inner scope's callbacks."""
    calls: list[str] = []

    def first(*args: Any, **kwargs: Any) -> None:
        calls.append("first")

    def second(*args: Any, **kwargs: Any) -> None:
        calls.append("second")

    api = API("https://example.com/")
    requests_mock.get("https://example.com/items/", json=[])
    view = api._scoped({"hooks": {"response": first}})
    view.get("/items/", hooks={"response": second})
    assert calls == ["first", "second"]
