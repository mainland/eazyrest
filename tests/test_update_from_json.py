"""Authoritative updates to complete and partial JSON objects."""

from typing import Any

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


def test_unchanged_embedded_input_keeps_the_childs_own_update() -> None:
    """Merging the original embedding preserves a child with pending edits."""
    parent = Parent(json={"id": 1, "owner": {"id": 7, "name": "Ada"}})
    child = parent.owner
    child.name = "Hopper"
    parent.update_from_json({"owner": {"id": 7, "name": "Ada"}})
    assert parent.owner is child
    assert parent.owner.name == "Hopper"
