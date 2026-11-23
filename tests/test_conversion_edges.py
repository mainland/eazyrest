"""Edges of conversion that the other tests leave out."""

from __future__ import annotations

import datetime
import enum
from typing import Any, NewType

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
    assert obj.first is tag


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


class Strict(enum.Enum):
    """An enum whose ``_missing_()`` has a message of its own."""

    A = "a"

    @classmethod
    def _missing_(cls, value: object) -> Any:
        raise ValueError("no such status in the catalog")


def test_an_enums_own_value_error_keeps_its_message() -> None:
    """Only the message that Python writes, which quotes the value, goes."""

    @json_object
    class Holder(JSONObject):
        """A model with a field of the enum."""

        class_url = "/holders/"
        id: int
        value: Strict

    with pytest.raises(FieldConversionError) as caught:
        _ = Holder(json={"id": 1, "value": "zzz"}).value
    assert str(caught.value).endswith("no such status in the catalog")
    assert "zzz" not in str(caught.value)


@pytest.mark.parametrize("text", ["09:30+24:00", "09:30+23:60", "09:30-24:00"])
def test_a_time_with_an_offset_out_of_range_has_eazyrests_message(
    text: str,
) -> None:
    """Python's own message for the offset is not the one that is raised."""

    @json_object
    class Holder(JSONObject):
        """A model with a time."""

        class_url = "/holders/"
        id: int
        value: datetime.time

    with pytest.raises(FieldConversionError) as caught:
        _ = Holder(json={"id": 1, "value": text}).value
    assert str(caught.value).endswith("Time has a UTC offset out of range")
