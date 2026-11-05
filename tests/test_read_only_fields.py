"""Server-maintained fields on model instances and in creation requests."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import API, JSONObject, json_object


class ModelBase(JSONObject):
    """Models served by the test API."""


ModelBase.register_api(API("https://mocked.example/"))


@json_object(
    read_only={"id", "stamp"},
    field_map={"id": "recordId"},
    write_map={"id": "inputId"},
)
class Record(ModelBase):
    """A server-keyed record with a computed stamp."""

    class_url = "/records/"
    id: int
    name: str
    stamp: int


@pytest.mark.parametrize("name", ["id", "pk", "recordId", "inputId", "stamp"])
def test_creation_refuses_server_fields(name: str, requests_mock: Any) -> None:
    """Each name for the server's key has the same write policy."""
    with pytest.raises(AttributeError, match="is read-only"):
        Record.create(fields={name: 7})
    assert not requests_mock.called


def test_server_fields_are_readable_and_load_by_key(
    requests_mock: Any,
) -> None:
    """The initial key identifies the resource whose fields are read."""
    server = {"recordId": 7, "name": "old", "stamp": 2}
    requests_mock.get("https://mocked.example/records/7/", json=server)
    record = Record(id=7)
    assert record.pk == 7
    assert record.stamp == 2
    assert record.json == server
    with pytest.raises(AttributeError, match=r"Record\.stamp is read-only"):
        record.stamp = 3
    assert requests_mock.call_count == 1


def test_a_refused_keyword_after_a_good_one_sends_nothing(
    requests_mock: Any,
) -> None:
    """An eager constructor validates its keywords before the first write."""
    with pytest.raises(AttributeError, match=r"Record\.stamp is read-only"):
        Record(id=7, name="new", stamp=2, write_mode="eager")
    assert not requests_mock.called


def test_server_can_assign_a_read_only_key_on_creation(
    requests_mock: Any,
) -> None:
    """Fields in the server's response are available on the created object."""
    post = requests_mock.post(
        "https://mocked.example/records/", json={"recordId": 7, "stamp": 4}
    )
    record = Record.create(name="new")
    assert record.pk == 7
    assert record.stamp == 4
    assert post.last_request.json() == {"name": "new"}
