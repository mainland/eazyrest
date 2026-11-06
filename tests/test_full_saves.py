"""Replacement writes include each writable field present on the resource."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from eazyrest import API, JSONObject, UsageError, json_object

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
