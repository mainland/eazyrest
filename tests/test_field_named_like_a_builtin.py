"""A structure's field may be named like a builtin that an annotation names.

With ``from __future__ import annotations`` the annotation ``list[int]`` of a
field named ``list`` is a string, and reading it must resolve ``list`` to the
builtin, not to the field's default or to a name that the class defines.
"""

from __future__ import annotations

from typing_extensions import TypedDict

from eazyrest import JSONObject, json_object


class Shelf(TypedDict):
    """A typed dict with a key named like the type of its annotation."""

    list: list[int]
    dict: dict[str, int]


@json_object
class Doc(JSONObject):
    """A model with a field of each structure."""

    class_url = "/docs/"
    id: int
    shelf: Shelf


def test_a_typed_dict_with_keys_named_like_builtins_is_read() -> None:
    """The keys read as a list and a mapping."""
    doc = Doc(
        json={
            "id": 1,
            "shelf": {"list": [1, 2], "dict": {"a": 1}},
        }
    )
    assert doc.shelf == {"list": [1, 2], "dict": {"a": 1}}
