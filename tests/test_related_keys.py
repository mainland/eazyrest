"""Tests of the keys that a relation reads, writes, and compares."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from typing import Any

import pytest

from eazyrest import (
    API,
    Client,
    FieldConversionError,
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


@json_object
class Post(RelatedBase):
    """Model with a relation and a list of relations."""

    class_url = "/posts/"

    id: int
    owner: User
    readers: list[User]


@json_object
class Feed(RelatedBase):
    """Model with a sequence of relations."""

    class_url = "/feeds/"

    id: int
    readers: Sequence[User]


def test_a_list_relation_refuses_an_embedded_object_without_a_key() -> None:
    """An item of a collection has a key, as a single relation has."""
    post = Post(json={"id": 1, "owner": 2, "readers": [3, {"x": 1}]})
    feed = Feed(json={"id": 1, "readers": [{"id": None}]})

    with pytest.raises(
        FieldConversionError,
        match=(
            r"Post\.readers: \[1\]: The item holds no key, "
            r"so it names no User"
        ),
    ):
        post.readers  # noqa: B018
    with pytest.raises(FieldConversionError, match=r"Feed\.readers: \[0\]"):
        feed.readers  # noqa: B018


def test_an_unread_list_with_a_keyless_item_does_not_stop_a_save(
    requests_mock: Any,
) -> None:
    """A list that the program did not read is not sent."""
    patch = requests_mock.patch("https://related.example/posts/1/", json={})
    post = Post(
        json={"id": 1, "owner": 2, "readers": [{"x": 1}, 3]},
        write_mode="lazy",
    )

    post.owner = User(id=5)
    post.save()

    assert patch.last_request.json() == {"owner": 5}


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


@json_object
class Roster(RelatedBase):
    """Model with a list of relations, a set, and a plain field."""

    class_url = "/rosters/"

    id: int
    title: str
    staff: list[User]
    crew: set[User]


def _roster(requests_mock: Any, **over: Any) -> Roster:
    """Return a lazy roster read from JSON, and serve its saves.

    Args:
        requests_mock: The mocked transport.
        **over: Members of the JSON to replace.

    Returns:
        The roster.
    """
    requests_mock.patch("https://related.example/rosters/1/", json={})
    return Roster(
        json={
            "id": 1,
            "title": "t",
            "staff": [1, 2],
            "crew": [5, 6],
            **over,
        },
        write_mode="lazy",
    )


def _sent_bodies(requests_mock: Any) -> list[Any]:
    """Return the JSON body of each write that the transport received."""
    return [
        r.json() for r in requests_mock.request_history if r.method == "PATCH"
    ]


def test_an_item_without_a_key_names_its_position(
    requests_mock: Any,
) -> None:
    """The error names the position, and a save of another field is sent."""
    roster = _roster(requests_mock, staff=[1, {"x": 1}])

    roster.title = "u"
    roster.save()

    assert _sent_bodies(requests_mock) == [{"title": "u"}]
    with pytest.raises(
        FieldConversionError, match=r"Roster\.staff: \[1\]: The item"
    ):
        roster.staff  # noqa: B018


def test_a_saved_list_is_not_sent_with_the_next_save(
    requests_mock: Any,
) -> None:
    """After a save, the list that was sent is the one that the server has."""
    roster = _roster(requests_mock)

    roster.staff.append(User(id=4))
    roster.save()
    roster.title = "z"
    roster.save()

    assert _sent_bodies(requests_mock) == [
        {"staff": [1, 2, 4]},
        {"title": "z"},
    ]


def test_a_set_member_removed_and_added_again_is_not_a_change(
    requests_mock: Any,
) -> None:
    """A set is compared without order, so a new order sends nothing."""
    roster = _roster(requests_mock)

    for key in (5, 6):
        roster.crew.discard(User(id=key))
        roster.crew.add(User(id=key))
    roster.save()

    assert _sent_bodies(requests_mock) == []


@pytest.mark.parametrize(
    "name",
    [
        "id",
        "id__exact",
        "id__gt",
        "id__gte",
        "id__lt",
        "id__lte",
        "owner",
        "owner__exact",
        "owner__gt",
    ],
)
@pytest.mark.parametrize("value", [[7, 8], (7, 8), {7, 8}])
def test_a_lookup_of_one_value_refuses_a_collection(
    name: str, value: Any, requests_mock: Any
) -> None:
    """A server applies one of a repeated parameter, so none is sent."""
    requests_mock.get("https://related.example/posts/", json=[])

    for call in (
        lambda: list(Post.filter(**{name: value})),
        lambda: list(Post.filter(params={name: value})),
        lambda: Post.get(**{name: value}),
    ):
        with pytest.raises(ValueError, match=rf"parameter {name} for Post"):
            call()

    assert requests_mock.call_count == 0


def test_a_lookup_of_several_values_and_a_collection_field_take_a_collection(
    requests_mock: Any,
) -> None:
    """The refusal leaves the parameters that are meant to take several."""
    requests_mock.get("https://related.example/posts/", json=[])

    list(Post.filter(id__in=[7, 8], readers=[1, 2]))

    assert requests_mock.last_request.qs == {
        "id__in": ["7,8"],
        "readers": ["1", "2"],
    }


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


def test_a_refused_save_of_a_list_names_the_item_and_a_later_save_sends_it(
    requests_mock: Any,
) -> None:
    """The position of a bad item is named, and a mended list is one PATCH."""
    patch = requests_mock.patch("https://related.example/posts/1/", json={})
    post = Post(
        json={"id": 1, "owner": 1, "readers": [2, 3]}, write_mode="lazy"
    )
    post.readers.append("4")  # type: ignore[arg-type]

    with pytest.raises(FieldConversionError, match=r"Post\.readers: \[2\]"):
        post.save()
    assert not patch.called

    post.readers[2] = User(id=4)
    post.save()

    assert [call.json() for call in patch.request_history] == [
        {"readers": [2, 3, 4]}
    ]
