"""Authoritative updates to complete and partial JSON objects."""

from typing import Any
from uuid import UUID

import pytest

from eazyrest import API, JSONObject, json_object

ROOT = "https://updates.example/"
URL = ROOT + "parents/1/"


@json_object
class Child(JSONObject):
    """A child with observable raw input."""

    class_url = "children/"
    id: int
    name: str
    raw: Any


@json_object
class Parent(JSONObject):
    """A model with an owner and an ordinary field."""

    class_url = "parents/"
    id: int
    name: str
    owner: Child
    raw: Any


@json_object(pk="key", field_map={"key": "ID"})
class UUIDUser(JSONObject):
    """A user whose wire key differs from its field name."""

    class_url = "uuid-users/"
    key: UUID
    name: str


def test_update_from_json_copies_nested_payload_values() -> None:
    """The copied payload retains its raw type and owns its nested values."""
    parent = Parent(json={"id": 1, "raw": 7})
    old = parent.raw
    parent.update_from_json({"raw": 7.0})
    assert type(old) is int
    observed = parent.raw
    assert type(observed) is float

    items = [{"value": 4}]
    parent.update_from_json({"raw": items})
    items[0]["value"] = 5
    assert parent.raw == [{"value": 4}]


def test_update_from_json_merges_partial_payload_and_invalidates_cache() -> (
    None
):
    """A change in numeric type replaces the cached child."""
    parent = Parent(json={"id": 1, "owner": {"id": 7, "raw": 1}})
    child = parent.owner
    parent.update_from_json({"owner": {"id": 7, "raw": 1.0}})
    assert parent.owner is not child
    assert type(parent.owner.raw) is float
    assert parent.id == 1


def test_unchanged_embedded_input_keeps_the_childs_own_update() -> None:
    """Merging the original embedding preserves a child with pending edits."""
    parent = Parent(json={"id": 1, "owner": {"id": 7, "name": "Ada"}})
    child = parent.owner
    child.name = "Hopper"
    parent.update_from_json({"owner": {"id": 7, "name": "Ada"}})
    assert parent.owner is child
    assert parent.owner.name == "Hopper"


def test_update_from_json_discards_pending_updates_for_incoming_fields(
    requests_mock: Any,
) -> None:
    """The next PATCH sends only the surviving pending field."""
    parent = Parent(
        json={"id": 1, "name": "old", "raw": 0},
        api=API(ROOT),
        write_mode="lazy",
    )
    parent.name = "local"
    parent.raw = 2
    parent.update_from_json({"name": "server"})
    patch = requests_mock.patch(
        URL, json={"id": 1, "name": "server", "raw": 2}
    )
    parent.save()
    assert patch.last_request.json() == {"raw": 2}
    assert parent.name == "server"


@pytest.mark.parametrize("sends_key", [False, True])
def test_update_from_json_partial_payload_loads_missing_fields(
    requests_mock: Any, sends_key: bool
) -> None:
    """Load a missing field once and preserve unsent values and the key."""
    parent = Parent(id=1, api=API(ROOT), write_mode="lazy")
    parent.update_from_json({"name": "first"})
    assert parent.name == "first"
    parent.name = "pending"
    assert requests_mock.call_count == 0

    response = {"id": 1} if sends_key else {}
    get = requests_mock.get(
        URL, json={**response, "owner": 7, "name": "server"}
    )
    assert parent.owner.pk == 7
    assert parent.name == "pending"
    assert parent._json is not None
    assert parent._json["name"] == "server"
    assert parent.id == parent.json["id"] == 1
    for _ in range(2):
        with pytest.raises(AttributeError):
            _ = parent.raw
    assert get.call_count == 1


def test_detail_response_without_primary_key_keeps_identity(
    requests_mock: Any,
) -> None:
    """Use the addressed key for the next write after a detail load."""
    parent = Parent(id=1, api=API(ROOT), write_mode="lazy")
    requests_mock.get(URL, json={"name": "old"})
    assert parent.name == "old"
    assert parent.pk == parent.json["id"] == 1
    patch = requests_mock.patch(URL, json={"id": 1, "name": "new"})
    parent.name = "new"
    parent.save()
    assert patch.last_request.json() == {"name": "new"}


@pytest.mark.parametrize("loaded", [False, True])
def test_update_from_json_matches_decoded_uuid_primary_keys(
    loaded: bool,
) -> None:
    """A UUID key accepts equivalent wire spellings and refuses another key."""
    token = UUID("11111111-aaaa-bbbb-cccc-000000000001")
    user = UUIDUser(json={"ID": str(token)}) if loaded else UUIDUser(key=token)
    user.update_from_json({"name": "Ada"})
    assert user.pk == token
    assert user.json["ID"] == str(token)
    user.update_from_json({"ID": token.hex.upper(), "name": "Grace"})
    assert user.pk == token
    with pytest.raises(ValueError, match="primary key"):
        user.update_from_json({"ID": str(UUID(int=0)), "name": "rejected"})
    assert user.name == "Grace"


def test_json_returns_a_new_mapping_on_each_call() -> None:
    """Top-level edits to working JSON leave server and queued values alone."""
    parent = Parent(json={"id": 1, "name": "old"}, write_mode="lazy")
    parent.name = "new"
    first = parent.json
    second = parent.json
    assert first is not second
    first["name"] = "edited"
    first["extra"] = 1
    assert parent.json == second == {"id": 1, "name": "new"}
    assert parent.name == "new"
    assert parent._json == {"id": 1, "name": "old"}
    assert parent._pending_updates == {"name": "new"}
