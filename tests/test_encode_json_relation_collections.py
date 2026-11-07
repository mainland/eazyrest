"""``encode_json()`` encodes the collections of relations that fields take."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import JSONObject, encode_json, json_object


@json_object(pk="slug")
class Tag(JSONObject):
    """A related model keyed by text."""

    class_url = "/tags/"
    slug: str


A, B = Tag(slug="a"), Tag(slug="b")


@pytest.mark.parametrize(
    ("annotation", "value", "expected"),
    [
        (list[Tag], [A, B], ["a", "b"]),
        (set[Tag], {B, A}, ["a", "b"]),
        (list[Tag] | None, None, None),
    ],
)
def test_the_collections_that_a_field_takes_are_encoded(
    annotation: Any, value: Any, expected: Any
) -> None:
    """A sequence and a set of relations encode as lists of keys."""
    assert encode_json(value, annotation) == expected
