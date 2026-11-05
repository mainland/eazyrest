"""Transport options accepted by model queries and writes."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from eazyrest import API, JSONObject, RedirectError, json_object
from eazyrest._models import _Client

BASE = "https://example.com/v1/"


@json_object
class Note(JSONObject):
    """Model whose requests the tests send."""

    class_url = "/notes/"

    id: int
    text: str


Note.register_api(API(BASE))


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


def _note() -> Note:
    """Return a note that can be written."""
    return Note(json={"id": 1, "text": "a"})


def _changed() -> Note:
    """Return a note with a pending change."""
    note = _note()
    note.set_write_mode("lazy")
    note.text = "b"
    return note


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


@pytest.mark.parametrize("method", ["create", "save", "delete"])
@pytest.mark.parametrize("status", [300, 304, 307, 308])
@pytest.mark.parametrize("follow", [False, True])
def test_model_write_requires_confirmation(
    requests_mock: Any, method: str, status: int, follow: bool
) -> None:
    """A terminal 3xx preserves pending edits and its response."""
    http = {"create": "POST", "save": "PATCH", "delete": "DELETE"}[method]
    url = BASE + ("notes/" if method == "create" else "notes/1/")
    requests_mock.register_uri(
        http, url, status_code=status, headers={"Location": "/elsewhere/"}
    )
    note = _changed()
    options = {"allow_redirects": follow}
    write = Note.create if method == "create" else getattr(note, method)
    with pytest.raises(RedirectError) as error:
        write(request_options=options)
    assert error.value.response is not None
    assert error.value.response.status_code == status
    assert note._pending_updates == {"text": "b"}
    assert requests_mock.call_count == 1
