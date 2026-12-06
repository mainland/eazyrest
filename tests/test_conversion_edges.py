"""Edges of conversion that the other tests leave out."""

from __future__ import annotations

import datetime
from typing import NamedTuple, NewType

import pytest
import requests_mock

from eazyrest import API, FieldConversionError, JSONObject, json_object

BASE = "https://conversion-edges.example/"
api = API(BASE)


@json_object(pk="slug")
class Tag(JSONObject):
    """A related model with a bulk lookup."""

    class_url = "/tags/"
    slug: str

    @classmethod
    def bulk_get_by_pks(  # type: ignore[no-untyped-def]
        cls, pks, *, api, **kwargs
    ):
        """Give each key an object without a request."""
        return {pk: cls(json={"slug": pk}) for pk in pks}


Tags = NewType("Tags", list[Tag])
OneTag = NewType("OneTag", Tag)
MaybeTags = NewType(  # type: ignore[valid-newtype]
    "MaybeTags", set[Tag] | None
)


@json_object
class Post(JSONObject):
    """A model whose relations are declared through ``NewType``."""

    class_url = "/posts/"
    id: int
    tags: Tags
    first: OneTag
    tagset: MaybeTags


Tag.register_api(api)
Post.register_api(api)


def post() -> Post:
    """Return a post that names its tags by key."""
    return Post(json={"id": 1, "tags": ["a"], "first": "a", "tagset": ["a"]})


def test_a_newtype_of_a_model_reads_and_takes_an_assigned_object() -> None:
    """A ``NewType`` of a model, or of a collection of models, is its type."""
    obj = post()
    assert isinstance(obj.first, Tag)
    assert obj.first.pk == "a"
    assert [tag.pk for tag in obj.tags] == ["a"]
    assert obj.tagset is not None
    assert {tag.pk for tag in obj.tagset} == {"a"}
    tag = Tag(slug="b")
    obj.tags = Tags([tag])
    obj.first = OneTag(tag)
    assert [item.pk for item in obj.tags] == ["b"]
    assert obj.first.pk == "b"


@pytest.mark.parametrize("field", ["tags", "tagset"])
def test_a_bare_key_added_in_place_to_a_newtype_collection_is_refused(
    field: str,
) -> None:
    """The collection's items are objects, as they are without the alias."""
    obj = post()
    if field == "tags":
        obj.tags.append("b")  # type: ignore[arg-type]
    else:
        assert obj.tagset is not None
        obj.tagset.add("b")
    with pytest.raises(FieldConversionError, match="added in place"):
        obj.save()


def test_a_newtype_of_a_model_is_prefetched_in_one_request() -> None:
    """Each alias is a relation that a prefetch can load."""
    with requests_mock.Mocker() as mocker:
        mocker.get(
            BASE + "posts/",
            json=[{"id": 1, "tags": ["a"], "first": "a", "tagset": ["a"]}],
        )
        (obj,) = Post.filter(prefetch=["tags", "first", "tagset"])
    assert mocker.call_count == 1
    assert obj.first.json == {"slug": "a"}


def test_a_merge_keeps_the_objects_of_a_newtype_collection() -> None:
    """The alias does not hide the relation from a merge."""
    obj = post()
    tag = obj.tags[0]
    obj.update_from_json({"tags": ["a"]})
    assert obj.tags[0] is tag


class Point(NamedTuple):
    """A tuple class with fields."""

    x: int
    when: datetime.date


class Moved(Point):
    """A subclass that inherits the fields and declares none."""


def test_a_named_tuple_that_inherits_its_fields_is_admitted() -> None:
    """The subclass reads as its own class, with the inherited fields."""

    @json_object
    class Holder(JSONObject):
        """A model with a field of the subclass."""

        class_url = "/holders/"
        id: int
        value: Moved

    value = Holder(json={"id": 1, "value": [1, "2024-01-02"]}).value
    assert value == Moved(1, datetime.date(2024, 1, 2))
    assert type(value) is Moved
