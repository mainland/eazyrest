"""Edges of a merge, a load, and a response that the other tests leave out."""

from __future__ import annotations

import uuid

import pytest

from eazyrest import API, JSONObject, json_object

BASE = "https://merge-edges.example/"
api = API(BASE)
KEY = uuid.UUID("abcdef12-1234-5678-1234-567812345abc")


@json_object
class Doc(JSONObject):
    """A related model with a UUID key."""

    class_url = "/docs/"
    id: uuid.UUID


@json_object
class Shelf(JSONObject):
    """A model that holds documents."""

    class_url = "/shelves/"
    id: int
    title: str
    cover: Doc
    papers: list[Doc]


for model in (Doc, Shelf):
    model.register_api(api)


def shelf() -> Shelf:
    """Return a shelf that holds the document by its key."""
    return Shelf(
        json={
            "id": 1,
            "title": "t",
            "cover": str(KEY),
            "papers": [str(KEY)],
        }
    )


@pytest.mark.parametrize(
    "spelling",
    [str(KEY).upper(), KEY.hex, KEY.hex.upper(), f"{{{KEY}}}"],
    ids=["upper", "hex", "upper_hex", "braces"],
)
def test_a_merge_that_spells_a_uuid_key_otherwise_keeps_the_objects(
    spelling: str,
) -> None:
    """The key is the same key, so the related objects stay."""
    obj = shelf()
    cover, paper = obj.cover, obj.papers[0]
    obj.update_from_json({"cover": spelling, "papers": [spelling]})
    assert obj.cover is cover
    assert obj.papers[0] is paper
