"""Authoritative updates to complete and partial JSON objects."""

from typing import Any
from uuid import UUID

import pytest

from eazyrest import JSONObject, json_object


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


def test_unchanged_embedded_input_keeps_the_childs_own_update() -> None:
    """Merging the original embedding preserves a child with pending edits."""
    parent = Parent(json={"id": 1, "owner": {"id": 7, "name": "Ada"}})
    child = parent.owner
    child.name = "Hopper"
    parent.update_from_json({"owner": {"id": 7, "name": "Ada"}})
    assert parent.owner is child
    assert parent.owner.name == "Hopper"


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
