"""Replacement writes include each writable field present on the resource."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import pytest
from requests_mock import ANY as requests_mock_ANY

from eazyrest import API, JSONObject, RedirectError, UsageError, json_object

if TYPE_CHECKING:
    from builtins import int as FutureAmount


class MockedBase(JSONObject):
    """Detail resources on the mock API."""


MockedBase.register_api(API("https://mocked.example/"))


@json_object
class User(MockedBase):
    """Owner represented by its identifier on a write."""

    id: int


@json_object(write_only={"password"}, write_map={"owner": "owner_id"})
class MockedDoc(MockedBase):
    """Document with a mapped owner and a write-only password."""

    class_url = "/docs/"
    id: int
    title: str
    body: str
    tags: list[str]
    owner: User
    password: str


DOC_URL = "https://mocked.example/docs/1/"
DOC_JSON = {
    "id": 1,
    "title": "old",
    "body": "keep",
    "tags": ["a"],
    "owner": 2,
}


@pytest.mark.parametrize("source", ["push", "create", "write-only"])
def test_full_save_completes_partial_state(
    requests_mock: Any, source: str
) -> None:
    """Replacement writes load fields unknown to a partial object.

    Args:
        source: Operation that established the partial state.
    """
    detail = requests_mock.get(
        DOC_URL,
        json={**DOC_JSON, "title": "new" if source == "create" else "old"},
    )
    put = requests_mock.put(DOC_URL, status_code=204)
    if source == "create":
        requests_mock.post("https://mocked.example/docs/", json={"id": 1})
        doc = MockedDoc.create(title="new")
    else:
        doc = MockedDoc(id=1)
        if source == "push":
            doc.update_from_json({"title": "old"})
            doc.title = "new"
        else:
            requests_mock.patch(DOC_URL, json={"id": 1})
            doc.password = "dummy"
            doc.save()

    doc.save(full=True)

    assert detail.call_count == 1
    assert put.last_request.json() == {
        "id": 1,
        "title": "old" if source == "write-only" else "new",
        "body": "keep",
        "tags": ["a"],
        "owner_id": 2,
    }
    assert doc._pending_updates == {}


def test_mapped_write_only_field_stays_out_of_full_save_state(
    requests_mock: Any,
) -> None:
    """Full and eager writes keep a write-only value only until it is sent."""

    @json_object(write_only={"password"}, write_map={"password": "secret"})
    class Account(MockedBase):
        class_url = "/accounts/"

        id: int
        name: str
        password: str

    url = "https://mocked.example/accounts/1/"
    put = requests_mock.put(url, json={"id": 1, "password": "echo"})
    account = Account(json={"id": 1, "name": "Ada"})
    account.password = "dummy"

    account.save(full=True)

    assert put.last_request.json() == {
        "id": 1,
        "name": "Ada",
        "secret": "dummy",
    }
    assert "password" not in account.json
    assert account._pending_updates == {}

    patch = requests_mock.patch(url, status_code=204)
    account.set_write_mode("eager")
    account.password = "next"

    assert patch.last_request.json() == {"secret": "next"}
    assert "password" not in account.json


@json_object(read_only={"id", "stamp"})
class Stamped(MockedBase):
    """Record with a server-assigned key and stamp."""

    class_url = "/stamped/"
    id: int
    stamp: list[int]
    title: str


def test_full_save_loads_and_sends_only_writable_fields(
    requests_mock: Any,
) -> None:
    """The read-only key addresses the PUT and the server retains its stamp."""
    url = "https://mocked.example/stamped/1/"
    requests_mock.get(
        url, json={"id": 1, "title": "old", "stamp": [1], "extra": 2}
    )
    put = requests_mock.put(url, status_code=204)
    obj = Stamped(id=1)
    obj.save(full=True)
    assert [r.method for r in requests_mock.request_history] == ["GET", "PUT"]
    assert put.last_request.json() == {"title": "old"}
    assert obj.json == {"id": 1, "title": "old", "stamp": [1], "extra": 2}


def test_full_save_skips_absent_fields_and_retries_unresolved_types(
    requests_mock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read a declared type only for a field that the object will send."""

    @json_object
    class Thing(MockedBase):
        class_url = "/things/"
        id: int
        title: str
        amount: FutureAmount

    put = requests_mock.put(
        "https://mocked.example/things/1/", status_code=204
    )
    obj = Thing(json={"id": 1, "title": "old", "amount": 3})
    obj.title = "new"
    with pytest.raises(NameError, match="FutureAmount"):
        obj.save(full=True)
    assert obj._pending_updates == {"title": "new"}
    assert not put.called
    Thing(json={"id": 1, "title": "present"}).save(full=True)
    assert put.last_request.json() == {"id": 1, "title": "present"}
    monkeypatch.setitem(globals(), "FutureAmount", int)
    obj.save(full=True)
    assert put.last_request.json() == {"id": 1, "title": "new", "amount": 3}


def test_full_save_checks_the_api_of_an_existing_object(
    requests_mock: Any,
) -> None:
    """A changed class attribute cannot redirect an existing object's PUT."""

    class Base(JSONObject):
        pass

    @json_object
    class Later(Base):
        class_url = "/later/"
        id: int
        name: str

    record = Later(
        json={"id": 1, "name": "old"}, api=API("https://first.example/")
    )
    record.name = "new"
    Base.api = API("https://second.example/")
    try:
        with pytest.raises(UsageError, match=r"Base\.register_api"):
            record.save(full=True)
    finally:
        del Base.api
    assert not requests_mock.called
    assert record._pending_updates == {"name": "new"}


def test_empty_multipart_list_is_rejected_before_sending(
    requests_mock: Any,
) -> None:
    """An empty list cannot silently disappear from a multipart update."""
    doc = MockedDoc(json=DOC_JSON)
    doc.tags = []

    with pytest.raises(TypeError, match="tags"):
        doc.save(files={"image": ("dummy.txt", b"dummy")})

    assert not requests_mock.called
    assert doc._pending_updates == {"tags": []}


@pytest.mark.parametrize("status", [301, 303, 308])
@pytest.mark.parametrize(
    "operation", ["create", "save", "full_save", "delete"]
)
def test_model_write_answered_with_a_redirect_raises_without_resending(
    requests_mock: Any, operation: str, status: int
) -> None:
    """A model write never follows a redirect, even if asked to.

    Args:
        operation: The model write to send.
        status: Redirect status code that the server returns.
    """
    method = {
        "create": "POST",
        "save": "PATCH",
        "full_save": "PUT",
        "delete": "DELETE",
    }[operation]
    url = "https://mocked.example/docs/" + (
        "" if operation == "create" else "1/"
    )
    requests_mock.register_uri(
        method, url, status_code=status, headers={"Location": "/moved/"}
    )
    moved = requests_mock.register_uri(
        requests_mock_ANY, "https://mocked.example/moved/", json=DOC_JSON
    )
    options = {"allow_redirects": True}
    doc = MockedDoc(json=DOC_JSON)
    doc.title = "new"
    writes: dict[str, Callable[[], object]] = {
        "create": lambda: MockedDoc.create(
            title="new", request_options=options
        ),
        "save": lambda: doc.save(request_options=options),
        "full_save": lambda: doc.save(full=True, request_options=options),
        "delete": lambda: doc.delete(request_options=options),
    }

    with pytest.raises(RedirectError, match=f"{method} {url} was answered"):
        writes[operation]()

    assert requests_mock.call_count == 1
    assert not moved.called


@pytest.mark.parametrize("status", [307, 308])
def test_multipart_write_answered_with_a_redirect_is_sent_once(
    requests_mock: Any, status: int
) -> None:
    """A redirect does not make a multipart write resend its upload."""
    requests_mock.post(
        "https://mocked.example/docs/",
        status_code=status,
        headers={"Location": "/created/"},
    )
    created = requests_mock.post(
        "https://mocked.example/created/", json={"id": 1}
    )
    upload = io.BytesIO(b"skipHELLO")
    upload.seek(4)

    with pytest.raises(RedirectError, match=f"status {status}"):
        MockedDoc.create(title="new", files={"image": ("test.txt", upload)})

    (sent,) = requests_mock.request_history
    assert b"HELLO" in sent.body
    assert not created.called


def test_unfollowed_redirects_allow_a_completed_write(
    requests_mock: Any,
) -> None:
    """With ``allow_redirects=False``, a 2xx write is still acknowledged."""
    patch = requests_mock.patch(DOC_URL, status_code=204)
    doc = MockedDoc(json=DOC_JSON)
    doc.title = "new"

    doc.save(request_options={"allow_redirects": False})

    assert patch.last_request.json() == {"title": "new"}
    assert doc._pending_updates == {}


@pytest.mark.parametrize("location", ["/n\x85x", "http://[bad/", "//[::1"])
def test_write_refuses_an_unparsable_location_that_it_does_not_follow(
    requests_mock: Any, location: str
) -> None:
    """A ``Location`` that cannot be parsed raises the write's error.

    Args:
        location: The redirect's ``Location`` header.
    """
    requests_mock.post(
        "https://mocked.example/docs/",
        status_code=302,
        headers={"Location": location},
    )

    with pytest.raises(RedirectError, match="answered with status 302"):
        MockedDoc.create(title="new")


@pytest.mark.parametrize(
    ("location", "setup"),
    [
        ("http://127.0.0.1:99999/x", "authorization"),
        ("http://127.0.0.1:abc/x", "authorization"),
        ("http://localhost:99999/x", "no_proxy"),
        ("http://localhost:abc/x", "no_proxy"),
    ],
)
def test_write_refuses_an_unreadable_port_that_it_does_not_follow(
    redirect_server: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    location: str,
    setup: str,
) -> None:
    """Requests cannot prepare the next request, so the write is refused.

    Args:
        location: The redirect's ``Location`` header.
        setup: ``authorization`` for a session that sends credentials, or
            ``no_proxy`` for an environment that lists hosts to reach directly.
    """
    api = API(redirect_server(location))
    if setup == "authorization":
        api.session.headers["Authorization"] = "Token dummy"
    else:
        monkeypatch.setenv("NO_PROXY", "example.invalid")

    with pytest.raises(RedirectError, match="answered with status 302"):
        MockedDoc.create(title="new", api=api)
