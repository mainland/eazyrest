"""Transport options accepted by model queries and writes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import requests

from eazyrest import API, JSONObject, RedirectError, json_object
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


def _note() -> Note:
    """Return a note that can be written."""
    return Note(json={"id": 1, "text": "a"})


WRITES: dict[str, Call] = {
    "write_options": lambda options: (
        _note().write_options(**options).__enter__()
    ),
    "save": lambda options: _changed().save(request_options=options),
    "delete": lambda options: _note().delete(request_options=options),
    "create": lambda options: Note.create(id=2, request_options=options),
}


def _changed() -> Note:
    """Return a note with a pending change."""
    note = _note()
    note.set_write_mode("lazy")
    note.text = "b"
    return note


@pytest.mark.parametrize("call", WRITES.values(), ids=WRITES)
@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"json": {}}, "cannot set json, because the write builds"),
        ({"data": "x"}, "cannot set data, because the write builds"),
        ({"files": {}}, "cannot set files, because the write builds"),
        ({"stream": True}, "Model writes cannot stream"),
        ({"stream": True, "json": {}}, "cannot set json"),
        ({"method": "POST"}, "cannot set method"),
        ({"headers": []}, "headers request option must be a mapping"),
    ],
)
def test_a_write_refuses_what_it_cannot_send(
    requests_mock: Any, call: Call, options: Any, match: str
) -> None:
    """The error is raised before any request is sent."""
    with pytest.raises(TypeError, match=match):
        call(options)

    assert requests_mock.call_count == 0


@pytest.mark.parametrize("kind", ["query", "write"])
@pytest.mark.parametrize(
    "options",
    [
        {},
        {"timeout": 5},
        {"headers": {"X": "1"}},
        {"allow_redirects": False, "verify": False},
    ],
)
def test_both_kinds_take_the_options_that_requests_takes(
    kind: Any, options: dict[str, Any]
) -> None:
    """A copy of the options comes back."""
    assert _checked_request_options(options, kind) == options
    assert _checked_request_options(options, kind) is not options


def test_only_a_write_takes_params() -> None:
    """A query builds its own parameters."""
    assert _checked_request_options({"params": {"a": 1}}, "write") == {
        "params": {"a": 1}
    }
    with pytest.raises(TypeError, match="cannot set params"):
        _checked_request_options({"params": {"a": 1}}, "query")


def test_a_false_stream_is_dropped_by_a_query_and_kept_by_a_write() -> None:
    """Asking for no streaming is what a query does anyway."""
    assert _checked_request_options({"stream": False}, "query") == {}
    assert _checked_request_options({"stream": False}, "write") == {
        "stream": False
    }


@pytest.mark.parametrize("method", ["save", "delete"])
def test_object_write_sends_options(requests_mock: Any, method: str) -> None:
    """A call's headers and query parameters reach the request."""
    http_method = "PATCH" if method == "save" else "DELETE"
    sent = requests_mock.register_uri(
        http_method, BASE + "notes/1/", status_code=204
    )
    note = _changed()
    options = {"headers": {"If-Match": '"v1"'}, "params": {"rev": 2}}
    getattr(note, method)(request_options=options)
    assert sent.call_count == 1
    assert sent.last_request.headers["If-Match"] == '"v1"'
    assert sent.last_request.qs == {"rev": ["2"]}
    if method == "save":
        assert sent.last_request.json() == {"text": "b"}


@pytest.mark.parametrize("call", ["save", "delete"])
def test_invalid_options_preserve_pending_edits(
    requests_mock: Any, call: str
) -> None:
    """Refusing options leaves the change available for a corrected save."""
    note = _changed()
    with pytest.raises(TypeError, match="must be a mapping"):
        getattr(note, call)(request_options=[("headers", {})])
    assert not requests_mock.called
    assert note._pending_updates == {"text": "b"}


def test_save_checks_options_even_without_changes(requests_mock: Any) -> None:
    """An invalid option is refused before checking whether a PATCH is due."""
    with pytest.raises(TypeError, match="unknown"):
        _note().save(request_options={"unknown": None})
    assert not requests_mock.called


def test_delete_takes_request_options_by_keyword_only(
    requests_mock: Any,
) -> None:
    """Pass options for DELETE through its named argument."""
    with pytest.raises(TypeError, match="positional"):
        _note().delete({})  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="unexpected keyword"):
        _note().delete(headers={})  # type: ignore[call-arg]
    assert not requests_mock.called


@pytest.mark.parametrize("method", ["create", "save", "full", "delete"])
@pytest.mark.parametrize("status", [300, 304, 307, 308])
@pytest.mark.parametrize("follow", [False, True])
def test_model_write_requires_confirmation(
    requests_mock: Any, method: str, status: int, follow: bool
) -> None:
    """A terminal 3xx preserves pending edits and its response."""
    http = {
        "create": "POST",
        "save": "PATCH",
        "full": "PUT",
        "delete": "DELETE",
    }[method]
    url = BASE + ("notes/" if method == "create" else "notes/1/")
    requests_mock.register_uri(
        http, url, status_code=status, headers={"Location": "/elsewhere/"}
    )
    note = _changed()
    options = {"allow_redirects": follow}
    write = (
        Note.create
        if method == "create"
        else getattr(note, "save" if method == "full" else method)
    )
    kwargs: dict[str, Any] = {"request_options": options}
    if method == "full":
        kwargs["full"] = True
    with pytest.raises(RedirectError) as error:
        write(**kwargs)
    assert error.value.response is not None
    assert error.value.response.status_code == status
    assert note._pending_updates == {"text": "b"}
    assert requests_mock.call_count == 1


def test_write_options_reach_eager_assignments(requests_mock: Any) -> None:
    """Each eager ``PATCH`` in the block sends the block's options."""
    patch = requests_mock.patch(BASE + "notes/1/", status_code=204)
    todo = Note(json={"id": 1, "text": "a"}, write_mode="eager")

    with todo.write_options(headers={"If-Match": '"v1"'}) as same:
        assert same is todo
        todo.text = "b"

    assert patch.last_request.headers["If-Match"] == '"v1"'

    todo.text = "c"

    assert "If-Match" not in patch.last_request.headers


def test_write_options_reach_save_and_delete_but_not_loads(
    requests_mock: Any,
) -> None:
    """A lazy object sends the block's options with ``save()``, ``delete()``.

    Loading the object inside the block does not send them.
    """
    get = requests_mock.get(BASE + "notes/1/", json={"id": 1, "text": "a"})
    patch = requests_mock.patch(BASE + "notes/1/", status_code=204)
    delete = requests_mock.delete(BASE + "notes/1/", status_code=204)
    todo = Note(id=1)

    with todo.write_options(headers={"If-Match": '"v1"'}):
        todo.text = "b"
        assert not patch.called
        todo.save()
        todo.delete()

    assert "If-Match" not in get.last_request.headers
    assert patch.last_request.headers["If-Match"] == '"v1"'
    assert delete.last_request.headers["If-Match"] == '"v1"'


def test_write_options_nest_and_yield_to_request_options(
    requests_mock: Any,
) -> None:
    """Inner blocks and a call's ``request_options`` merge over outer ones."""
    patch = requests_mock.patch(BASE + "notes/1/", status_code=204)
    todo = Note(json={"id": 1, "text": "a"})

    with todo.write_options(headers={"X-Outer": "o", "X-Shared": "outer"}):
        with todo.write_options(headers={"X-Shared": "inner"}, timeout=7):
            todo.text = "b"
            todo.save(request_options={"headers": {"X-Call": "c"}})
            inner = patch.last_request
        todo.text = "c"
        todo.save()
        outer = patch.last_request

    assert inner.headers["X-Outer"] == "o"
    assert inner.headers["X-Shared"] == "inner"
    assert inner.headers["X-Call"] == "c"
    assert inner.timeout == 7
    assert outer.headers["X-Shared"] == "outer"
    assert outer.timeout != 7
    assert dict(todo._write_options) == {}


def test_write_options_are_restored_when_the_block_raises() -> None:
    """The block's options end with the block, even when it raises."""
    todo = Note(json={"id": 1, "text": "a"})

    with pytest.raises(RuntimeError), todo.write_options(timeout=1):
        raise RuntimeError

    assert dict(todo._write_options) == {}


@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"json": {}}, "cannot set json"),
        ({"stream": True}, "stream"),
        ({"method": "PUT"}, "cannot set method"),
    ],
)
def test_write_options_reject_invalid_options(
    options: dict[str, Any], match: str
) -> None:
    """Options that a write cannot send raise at the ``with`` statement.

    Args:
        options: Options that a write rejects.
        match: Pattern that the ``TypeError`` message should match.
    """
    todo = Note(json={"id": 1, "text": "a"})

    with pytest.raises(TypeError, match=match), todo.write_options(**options):
        pass

    assert dict(todo._write_options) == {}
