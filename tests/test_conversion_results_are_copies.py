"""What a field gives back is the caller's to change."""

from __future__ import annotations

from typing import Any, Literal

from eazyrest import JSONObject, json_object


@json_object
class Holder(JSONObject):
    """A model with a Literal field."""

    class_url = "/holders/"
    id: int
    kind: Literal["a", "b"]


def test_a_value_outside_a_literal_is_a_copy_of_the_json() -> None:
    """A field reads what the server sent, which a Literal does not check."""
    holder = Holder(json={"id": 1, "kind": ["x"]})
    value: Any = holder.kind
    value.append("y")
    assert holder.json["kind"] == ["x"]
