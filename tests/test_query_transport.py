"""Transport options apply to a model query and its creation on a miss."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import requests

from eazyrest import API, JSONObject, json_object
from eazyrest._models import _checked_request_options, _Client

BASE = "https://example.com/v1/"


@json_object
class Note(JSONObject):
    """Model whose requests the tests send."""

    class_url = "/notes/"

    id: int
    text: str


Note.register_api(API(BASE))

Call = Callable[[dict[str, Any]], object]


QUERIES: dict[str, Call] = {
    "filter": lambda options: Note.filter(request_options=options),
    "all": lambda options: Note.all(request_options=options),
    "get": lambda options: Note.get(request_options=options),
    "get_or_create": lambda options: Note.get_or_create(
        id=1, request_options=options
    ),
}


@pytest.mark.parametrize("call", QUERIES.values(), ids=QUERIES)
@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"json": {}}, "cannot set json, because a query sends no body"),
        ({"data": "x"}, "cannot set data, because a query sends no body"),
        ({"files": {}}, "cannot set files, because a query sends no body"),
        ({"params": {"a": 1}}, "cannot set params"),
        ({"stream": True}, "Queries read their responses"),
        ({"stream": True, "json": {}}, "cannot set json"),
        ({"stream": True, "params": {}}, "cannot set params"),
        ({"method": "POST"}, "cannot set method"),
        ([("headers", {})], "must be a mapping"),
        ({"headers": []}, "headers request option must be a mapping"),
    ],
)
def test_a_query_refuses_what_it_cannot_send(
    requests_mock: Any, call: Call, options: Any, match: str
) -> None:
    """The error is raised before any request is sent."""
    with pytest.raises(TypeError, match=match):
        call(options)

    assert requests_mock.call_count == 0


def test_no_options_give_an_empty_copy() -> None:
    """An empty option mapping can be reused by the caller."""
    supplied: dict[str, Any] = {}
    checked = _checked_request_options(supplied, "query")
    assert checked == {}
    assert checked is not supplied


def test_query_accepts_stream_false(requests_mock: Any) -> None:
    """A query already reads the full response."""
    requests_mock.get(BASE + "notes/", json=[{"id": 1}])
    assert Note.get(request_options={"stream": False}).id == 1


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("found", [False, True], ids=["created", "found"])
def test_get_or_create_sends_request_options_to_both_requests(
    requests_mock: Any, explicit: bool, found: bool
) -> None:
    """Options apply during the lookup and creation and end before refresh."""
    client = API("https://tenant.example/v1/") if explicit else None
    base = (client or Note.api).base_url
    existing = [{"id": 1, "text": "item"}] if found else []
    requests_mock.get(base + "notes/", json=existing)
    requests_mock.post(base + "notes/", json={"id": 1, "text": "item"})
    options = {"headers": {"X-Trace": "example"}, "timeout": 2}
    obj, created = Note.get_or_create(
        id=1, api=client, request_options=options
    )
    assert created is (not found)
    assert obj._api_override is client
    assert [req.method for req in requests_mock.request_history] == (
        ["GET"] if found else ["GET", "POST"]
    )
    assert all(
        req.headers["X-Trace"] == "example" and req.timeout == 2
        for req in requests_mock.request_history
    )
    requests_mock.get(base + "notes/1/", json={"id": 1, "text": "updated"})
    obj.refresh()
    assert obj.text == "updated"
    assert "X-Trace" not in requests_mock.last_request.headers


def test_checked_request_options_reach_requests_made_by_the_collection_hook(
    requests_mock: Any,
) -> None:
    """A collection hook can send another request through the selected API."""

    class Rows(Note):
        @classmethod
        def collection_items(
            cls, payload: Any, *, api: _Client, **kwargs: Any
        ) -> Any:
            return api.get(payload["next"]).json()

    requests_mock.get(BASE + "notes/", json={"next": "more/"})
    requests_mock.get(BASE + "more/", json=[{"id": 3}])
    obj = Rows.get(request_options={"timeout": 2})
    assert obj.id == 3
    assert [req.timeout for req in requests_mock.request_history] == [2, 2]


def test_params_sends_request_options_parameter(requests_mock: Any) -> None:
    """The parameter mapping can still contain the wire name."""
    requests_mock.get(BASE + "notes/", json=[])
    list(Note.filter(params={"request_options": "wire"}))
    assert requests_mock.last_request.qs == {"request_options": ["wire"]}


@pytest.mark.parametrize("explicit", [False, True])
def test_query_creation_hooks_receive_the_original_api(
    requests_mock: Any, explicit: bool
) -> None:
    """The POST uses the query options while creation uses the object's API."""
    seen: list[tuple[str, object]] = []
    registered = API(BASE)
    selected = API("https://tenant.example/v1/") if explicit else registered
    argument = selected if explicit else None

    class Observed(Note):
        @classmethod
        def create(cls, **kwargs: Any) -> Any:
            seen.append(("create", kwargs["api"]))
            return super().create(**kwargs)

        def merge_response(self, *args: Any, **kwargs: Any) -> Any:
            seen.append(("merge", self.api))
            return super().merge_response(*args, **kwargs)

        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            seen.append(("constructor", self.api))

    Observed.register_api(registered)
    url = selected.resolve_url("/notes/")
    requests_mock.get(url, json=[])
    requests_mock.post(url, json={"id": 1})
    obj, created = Observed.get_or_create(
        id=1, api=argument, request_options={"timeout": 2}
    )
    assert created
    assert obj.api is selected
    assert seen == [
        ("create", argument),
        ("merge", selected),
        ("constructor", selected),
    ]
    assert [request.timeout for request in requests_mock.request_history] == [
        2,
        2,
    ]


def test_create_keeps_transport_options_out_of_the_wire_fields(
    requests_mock: Any,
) -> None:
    """A wire field can have the same name as the transport argument."""
    post = requests_mock.post(BASE + "notes/", json={"id": 1})
    record = Note.create(
        fields={"request_options": "wire"},
        request_options={"params": {"format": "json"}, "timeout": 2},
    )
    assert record.id == 1
    assert post.last_request.json() == {"request_options": "wire"}
    assert post.last_request.qs == {"format": ["json"]}
    assert post.last_request.timeout == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"json": {}},
        {"data": ""},
        {"files": []},
        {"stream": True},
        {"method": "PATCH"},
    ],
)
def test_creation_refuses_body_or_stream_options_before_sending(
    requests_mock: Any, bad: Any
) -> None:
    """Creation builds its own body and reads the response."""
    with pytest.raises(TypeError):
        Note.create(request_options=bad)
    assert requests_mock.call_count == 0


def test_lookup_keeps_an_explicit_false_stream_for_the_post(
    requests_mock: Any,
) -> None:
    """A lookup reads its response and the write receives its own options."""
    seen: list[dict[str, Any]] = []

    class ObservedAPI(API):
        def post(
            self, uri: str, *args: Any, **kwargs: Any
        ) -> requests.Response:
            seen.append(kwargs.copy())
            return super().post(uri, *args, **kwargs)

    client = ObservedAPI(BASE)
    requests_mock.get(BASE + "notes/", json=[])
    requests_mock.post(BASE + "notes/", json={"id": 1})
    _, created = Note.get_or_create(
        id=1, api=client, request_options={"stream": False}
    )
    assert created
    assert seen == [{"json": {"id": 1}, "stream": False}]


def test_collection_hook_uses_current_header_values(
    requests_mock: Any,
) -> None:
    """Each request reads the values in the query's supplied headers."""
    headers = {"X-Trace": "first"}

    class Rows(Note):
        @classmethod
        def collection_items(
            cls, payload: Any, *, api: _Client, **kwargs: Any
        ) -> Any:
            headers["X-Trace"] = "second"
            return api.get(payload["next"]).json()

    requests_mock.get(BASE + "notes/", json={"next": "more/"})
    requests_mock.get(BASE + "more/", json=[{"id": 3}])
    assert Rows.get(request_options={"headers": headers}).id == 3
    assert [r.headers["X-Trace"] for r in requests_mock.request_history] == [
        "first",
        "second",
    ]


@pytest.mark.parametrize("options", [None, {"timeout": 5}])
def test_hook_that_does_not_follow_a_redirect_gets_it_back(
    requests_mock: Any, options: dict[str, Any] | None
) -> None:
    """A hook's client returns a 3xx, in a query with options and without.

    Args:
        options: The query's ``request_options``, or ``None`` for none.
    """
    statuses: list[int] = []

    @json_object
    class Probe(Note):
        class_url = "/probes/"

        id: int

        @classmethod
        def collection_items(
            cls, payload: Any, *, api: _Client, **kwargs: Any
        ) -> Any:
            statuses.append(
                api.get("/moved/", allow_redirects=False).status_code
            )
            return super().collection_items(payload, api=api, **kwargs)

    requests_mock.get("https://example.com/v1/probes/", json=[{"id": 1}])
    requests_mock.get(
        "https://example.com/v1/moved/",
        status_code=301,
        headers={"Location": "/v1/elsewhere/"},
    )

    list(Probe.filter(request_options=options))

    assert statuses == [301]
