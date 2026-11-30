"""Tests of the keys that a relation reads, writes, and compares."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any

import pytest

from eazyrest import (
    API,
    Client,
    JSONObject,
    json_object,
)


class RelatedBase(JSONObject):
    """Models served by the mocked API."""


RelatedBase.register_api(API("https://related.example/"))


@json_object
class User(RelatedBase):
    """Model keyed by an ``int``."""

    class_url = "/users/"

    id: int


hook_calls: list[set[Any]] = []
"""The keys that a bulk hook received."""


@json_object
class Writer(RelatedBase):
    """Model with a bulk hook that records the keys it gets."""

    class_url = "/writers/"

    id: int

    @classmethod
    def bulk_get_by_pks(
        cls, pks: set[Any], *, api: Client | None = None, **kwargs: Any
    ) -> dict[Any, Writer]:
        """Return a writer for each key, after recording the keys."""
        hook_calls.append(set(pks))
        return {pk: cls(json={"id": pk}, api=api) for pk in pks}


@json_object
class Article(RelatedBase):
    """Model with relations that prefetch loads in bulk."""

    class_url = "/articles/"

    id: int
    writer: Writer
    editors: list[Writer]


@pytest.fixture(autouse=True)
def _clear_records() -> None:
    """Start each test with no recorded hook calls."""
    hook_calls.clear()


def _article(**fields: Any) -> dict[str, Any]:
    """Return an article's JSON with valid relations except the given."""
    return {
        "id": 1,
        "writer": 1,
        "editors": [],
    } | fields


def test_prefetch_hands_the_hook_each_key_once(requests_mock: Any) -> None:
    """Parents that share a key give the hook one key."""
    requests_mock.get(
        "https://related.example/articles/",
        json=[
            _article(writer=1, editors=[2, 1]),
            _article(id=2, writer=1, editors=[3]),
        ],
    )

    articles = list(Article.filter(prefetch=["writer", "editors"]))

    assert hook_calls == [{1}, {1, 2, 3}]
    assert [writer.pk for writer in articles[0].editors] == [2, 1]


@pytest.mark.parametrize(
    "annotation",
    [
        list[User | None],
        set[User | None],
        tuple[User | None, ...],
        list[User | None] | None,
    ],
)
def test_a_collection_of_optional_relations_is_refused(
    annotation: Any,
) -> None:
    """Every item has a key, so no item is ``None``."""
    with pytest.raises(TypeError, match=r"Bad\.items.*every item has a key"):
        _declare_items(annotation)


@pytest.mark.parametrize(
    "annotation",
    [
        list[list[User]],
        list[list[list[User]]],
        list[list[set[User]]],
        list[set[User]],
        tuple[list[User], ...],
        Collection[list[User]],
        Iterable[set[User]],
        list[Collection[User]],
        list[list[User] | None],
    ],
)
def test_a_collection_of_relation_collections_is_refused(
    annotation: Any,
) -> None:
    """A collection of relations holds relations and nothing else."""
    with pytest.raises(TypeError, match=r"Bad\.items.*collections of"):
        _declare_items(annotation)


@pytest.mark.parametrize(
    "annotation",
    [
        list[User] | None,
        list[int],
        list[int | None],
        list[list[int]],
        set[str | None],
    ],
)
def test_a_collection_that_holds_no_optional_or_nested_relation_is_admitted(
    annotation: Any,
) -> None:
    """The refusals are of relations, so values and outer optionals stay."""
    _declare_items(annotation)


def _declare_items(annotation: Any) -> Any:
    """Decorate a model whose field ``items`` has the given annotation.

    Args:
        annotation: Type of the field.

    Returns:
        The decorated model.
    """
    return json_object(
        type(
            "Bad",
            (RelatedBase,),
            {
                "class_url": "/bad/",
                "__annotations__": {"id": int, "items": annotation},
            },
        )
    )
