"""Names for the primary key of a newly created object."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import API, JSONObject, json_object


class WireBase(JSONObject):
    """Models on the mocked wire API."""


WireBase.register_api(API("https://wire.example/"))


@json_object(field_map={"id": "recordId"}, write_map={"id": "inputId"})
class Record(WireBase):
    """Model whose key is read and written under other JSON keys."""

    class_url = "/records/"

    id: int
    name: str


@pytest.mark.parametrize("name", ["id", "pk", "recordId", "inputId"])
def test_creation_sends_the_key_under_its_write_name(
    name: str, requests_mock: Any
) -> None:
    """An empty response leaves the supplied key in readable state."""
    posted = requests_mock.post("https://wire.example/records/", json={})
    record = Record.create(fields={name: 7})
    assert posted.last_request.json() == {"inputId": 7}
    assert record.json["recordId"] == 7
    assert record.pk == 7


@pytest.mark.parametrize("name", ["pk", "recordId", "inputId"])
def test_duplicate_creation_key_names_are_refused(
    name: str, requests_mock: Any
) -> None:
    """A second name cannot overwrite the first value of the key."""
    with pytest.raises(TypeError, match="Multiple fields"):
        Record.create(id=7, fields={name: 8})
    assert not requests_mock.called


@json_object(
    field_map={"id": "external"},
    write_map={"title": "external", "id": "inputId"},
)
class Ambiguous(WireBase):
    """Its key and another field share a name in opposite directions."""

    class_url = "/ambiguous/"
    id: int
    title: str


def test_ambiguous_creation_key_name_is_refused(requests_mock: Any) -> None:
    """The caller can name either field by its Python name."""
    with pytest.raises(TypeError, match="key id and also title"):
        Ambiguous.create(fields={"external": 7})
    assert not requests_mock.called
    posted = requests_mock.post("https://wire.example/ambiguous/", json={})
    Ambiguous.create(id=7, title="new")
    assert posted.last_request.json() == {"inputId": 7, "external": "new"}
