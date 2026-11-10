"""The executable contract for reading and writing related models."""

from __future__ import annotations

import copy
import enum
import json
import pickle
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Optional

import pytest
import requests_mock

from eazyrest import (
    API,
    FieldConversionError,
    JSONObject,
    ResponseShapeError,
    UsageError,
    encode_json,
    json_object,
)


class Base(JSONObject):
    """Models served by the mocked API."""


Base.register_api(API("https://rows.example/"))


@json_object
class User(Base):
    class_url = "/users/"
    id: int
    name: str


@json_object
class Admin(User):
    """A subclass that keeps User's key."""


@json_object(pk="slug")
class Tag(Base):
    class_url = "/tags/"
    slug: str


@json_object(field_map={"id": "postId"})
class Post(Base):
    """A post with two single relations."""

    class_url = "/posts/"
    id: int
    title: str
    owner: Optional[User]
    tag: Tag


class Level(int, enum.Enum):
    """An enum that mixes in a plain type."""

    HIGH = 3


@json_object(field_map={"level": "Level"})
class Colored(Base):
    """A model that takes an integer as a form field."""

    class_url = "/colored/"
    id: int
    level: int


@json_object
class Entry(Base):
    """A model with no key."""

    name: str


@json_object
class Labeled(Base):
    class_url = "/labeled/"
    id: int
    labels: list[str]
    codes: tuple[int, ...]
    queue: deque[str]
    pair: tuple[int, int]
    grid: list[list[str]]


LABELED: dict[str, Any] = {
    "id": 1,
    "labels": ["x"],
    "codes": [1],
    "queue": ["x"],
    "pair": [1, 2],
    "grid": [["x"]],
    "labelset": ["x"],
}


def labeled(**over: Any) -> Labeled:
    """Return a labeled object read with every field present."""
    return Labeled(json={**LABELED, **over})


def post(**over: Any) -> Post:
    """Return a post with the given field values."""
    return Post(json={"postId": 1, "owner": 7, "tag": "old", **over})


class World:
    """The mocked server and the requests that it saw."""

    def __init__(self, mocker: Any) -> None:
        self.mocker = mocker
        mocker.post(requests_mock.ANY, json={"postId": 9, "id": 9})
        mocker.patch(requests_mock.ANY, json={})
        mocker.put(requests_mock.ANY, json={})

    @property
    def count(self) -> int:
        return int(self.mocker.call_count)

    def body(self, call: Callable[[], Any], method: str) -> Any:
        """Run a call that sends one write and return its JSON body."""
        before = self.count
        call()
        sent = self.mocker.request_history[before:]
        assert [r.method for r in sent] == [method], [r.method for r in sent]
        return json.loads(sent[0].text) if sent[0].text else None


@dataclass(frozen=True)
class Row:
    """One cell of the contract."""

    section: str
    name: str
    check: Callable[[World], None]
    pending: str | None = None
    """Why the row does not hold yet, if it does not."""

    @property
    def id(self) -> str:
        return f"{self.section}/{self.name}"


ROWS: list[Row] = []


def row(
    section: str, pending: str | None = None
) -> Callable[[Callable[[World], None]], Callable[[World], None]]:
    """Register a function as a row of a section."""

    def register(check: Callable[[World], None]) -> Callable[[World], None]:
        ROWS.append(Row(section, check.__name__, check, pending))
        return check

    return register


@row("field-declarations")
def collections_of_values_admitted(world: World) -> None:
    @json_object
    class Values(Base):
        id: int
        items: list[int]
        tags: set[str]

    obj = Values(json={"id": 1, "items": [1, 2], "tags": ["a"]})
    assert obj.items == [1, 2]
    assert obj.tags == {"a"}


EQ = "equality-hashing-and-copies"


def assert_copy_refused(
    attempt: Callable[[], Any], model: str = "Post"
) -> None:
    """Assert that a copy or a pickle raises ``TypeError``, naming the fix."""
    with pytest.raises(TypeError) as caught:
        attempt()
    message = str(caught.value)
    assert f"A {model} object cannot be copied or pickled" in message
    assert f"{model}(json=obj.json)" in message
    assert "api=" in message


@row(EQ)
def a_shallow_copy_is_refused(world: World) -> None:
    original = post()
    assert_copy_refused(lambda: copy.copy(original))
    assert original.owner is not None
    assert_copy_refused(lambda: copy.copy(original.owner), "User")


@row(EQ)
def a_deep_copy_is_refused(world: World) -> None:
    original = post()
    assert_copy_refused(lambda: copy.deepcopy(original))


@row(EQ)
def a_pickle_is_refused_at_every_protocol(world: World) -> None:
    original = post()
    for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
        assert_copy_refused(lambda: pickle.dumps(original, protocol=protocol))


@row(EQ)
def a_container_that_holds_an_object_refuses_a_deep_copy(
    world: World,
) -> None:
    original = post()
    assert original.owner is not None
    for container in (
        [original],
        (original,),
        {"post": original},
        {original},
        {"related": [original.owner]},
    ):
        with pytest.raises(TypeError, match=r"Build another with"):
            copy.deepcopy(container)
        with pytest.raises(TypeError, match=r"Build another with"):
            pickle.dumps(container)


@row(EQ)
def a_refused_copy_leaves_the_object_as_it_was(world: World) -> None:
    original = post(title="old")
    original.title = "changed"
    json_before = original.json
    for attempt in (
        lambda: copy.copy(original),
        lambda: copy.deepcopy(original),
        lambda: pickle.dumps(original),
    ):
        with pytest.raises(TypeError):
            attempt()
    assert original.json == json_before
    assert original.title == "changed"


@row(EQ)
def an_object_rebuilt_from_the_json_keeps_the_api_given(
    world: World,
) -> None:
    api = API("https://given.example/")
    original = Post(json=post().json, api=api)
    rebuilt = Post(json=original.json, api=api)
    assert rebuilt.api is api
    assert rebuilt.owner is not None
    assert rebuilt.owner.api is api


@row("assigning-a-relation")
def a_refused_assignment_to_an_unloaded_object_sends_nothing(
    world: World,
) -> None:
    for status in (200, 404):
        world.mocker.get(requests_mock.ANY, status_code=status, json={})
        obj = PPost(id=1)
        child = PUser(id=7)
        with pytest.raises(FieldConversionError, match=r"PPost\.members"):
            obj.members = child  # type: ignore[assignment]
        assert obj._json is None
        with pytest.raises(FieldConversionError, match=r"PPost\.members"):
            PPost(id=1, members=child)
        assert world.count == 0


OWNER = "a-single-relation"


def assigned_owner_update(value: Any, world: World) -> Any:
    obj = post()
    obj.owner = value
    return world.body(obj.save, "PATCH")


def created_owner_body(value: Any, world: World) -> Any:
    return world.body(lambda: Post.create(owner=value), "POST")


SETSEQ = "a-set-given-to-a-plain-sequence-field"


@row(SETSEQ)
def a_set_given_to_a_plain_sequence_is_refused(world: World) -> None:
    obj = Labeled(json={"id": 1, "labels": [], "codes": [], "grid": []})
    for field, value in (
        ("labels", {"a", "b"}),
        ("codes", {1: 1, 2: 1}.keys()),
        ("grid", [frozenset({"a", "b"})]),
    ):
        with pytest.raises(
            FieldConversionError, match=rf"Labeled\.{field}: .*order"
        ):
            setattr(obj, field, value)
    obj.save()
    assert world.count == 0


@row(SETSEQ)
def a_set_given_to_a_fixed_length_tuple_is_refused(
    world: World,
) -> None:
    obj = labeled()
    with pytest.raises(FieldConversionError) as caught:
        obj.pair = {1, 2}  # type: ignore[assignment]
    message = str(caught.value)
    for name in ("Labeled.pair", "Fixed-length"):
        assert name in message
    assert obj.pair == (1, 2)
    obj.save()
    assert world.count == 0


@row(OWNER)
def a_key_or_object_of_the_model_is_sent_as_its_key(world: World) -> None:
    for value in (8, User(id=8), Admin(id=8)):
        assert assigned_owner_update(value, world) == {"owner": 8}
        assert created_owner_body(value, world) == {"owner": 8}


@row(OWNER)
def none_is_sent_as_null(world: World) -> None:
    assert assigned_owner_update(None, world) == {"owner": None}
    assert world.body(lambda: Post.create(owner=None), "POST") == {
        "owner": None
    }


@row(OWNER)
def a_key_in_json_reads_as_an_object(world: World) -> None:
    obj = post(owner=7)
    assert isinstance(obj.owner, User)
    assert obj.owner.pk == 7
    assert world.count == 0


@row(OWNER)
def an_embedded_object_is_read_without_a_request(world: World) -> None:
    obj = post(owner={"id": 7, "name": "a"})
    assert obj.owner is not None
    assert obj.owner.name == "a"
    assert world.count == 0


@row(OWNER)
def a_full_save_sends_an_embedded_owner_as_its_key(world: World) -> None:
    obj = post(owner={"id": 7})
    body = world.body(lambda: obj.save(full=True), "PUT")
    assert body["owner"] == 7


CREATE = "creating"


@row(CREATE)
def a_related_object_is_posted_as_its_key(world: World) -> None:
    assert world.body(lambda: Post.create(tag=Tag(slug="a")), "POST") == {
        "tag": "a"
    }
    assert world.body(lambda: Post.create(tag="a"), "POST") == {"tag": "a"}


@row("creation")
def related_objects_are_posted_as_keys(world: World) -> None:
    body = world.body(lambda: PPost.create(members=[PUser(id=7)]), "POST")
    assert body == {"members": [7]}


@row(CREATE)
def a_model_without_a_key_cannot_be_created(world: World) -> None:
    with pytest.raises(UsageError):
        Entry.create(name="x")
    assert world.count == 0


FULL = "full-saves-and-server-state"


@row(FULL)
def a_query_item_that_is_no_object_is_refused(world: World) -> None:
    bad: tuple[Any, ...] = (None, 7, [])
    for item in bad:
        world.mocker.get(
            requests_mock.ANY, json=[{"id": 1, "name": "a"}, item]
        )
        for call in (
            lambda: list(User.filter()),
            lambda: list(User.all()),
            lambda: User.get_page(),
        ):
            before = world.count
            with pytest.raises(ResponseShapeError, match=r"\[1\]"):
                call()
            assert world.count == before + 1
        world.mocker.get(requests_mock.ANY, json=[item])
        before = world.count
        with pytest.raises(ResponseShapeError, match=r"\[0\]"):
            User.get()
        assert world.count == before + 1


LISTS: list[list[dict[str, Any]]] = [[], [{"id": 7}, {"id": 8}]]
SCALARS: list[Any] = [7, "text"]
NOT_ONE_OBJECT: list[Any] = [*LISTS, *SCALARS]
"""Answers that are no one object: an empty list, two objects, a scalar."""


@row(FULL)
def a_write_answered_with_a_list_is_a_shape_error(world: World) -> None:
    for body in NOT_ONE_OBJECT:
        for method, mock in (("PATCH", world.mocker.patch), ("PUT", None)):
            if mock is None:
                mock = world.mocker.put
            mock(requests_mock.ANY, json=body)
            user = User(json={"id": 7, "name": "a"})
            user.name = "b"
            call: Callable[[], Any] = (
                user.save
                if method == "PATCH"
                else lambda: user.save(full=True)
            )
            before = world.count
            with pytest.raises(ResponseShapeError) as caught:
                call()
            error = caught.value
            assert world.count == before + 1
            assert error.response is not None
            assert error.response.json() == body
            # The change is still pending, so a save that works sends it.
            world.mocker.patch(requests_mock.ANY, json={})
            assert world.body(user.save, "PATCH") == {"name": "b"}
        eager = User(json={"id": 7, "name": "a"}, write_mode="eager")
        world.mocker.patch(requests_mock.ANY, json=body)
        before = world.count
        with pytest.raises(ResponseShapeError) as caught:
            eager.name = "b"
        error = caught.value
        assert world.count == before + 1
        assert error.response is not None
        assert error.response.json() == body


@row(FULL)
def a_response_that_is_a_list_of_one_object_is_read_as_that_object(
    world: World,
) -> None:
    body = [{"id": 7, "name": "b"}]
    world.mocker.patch(requests_mock.ANY, json=body)
    world.mocker.put(requests_mock.ANY, json=body)
    world.mocker.get(requests_mock.ANY, json=body)
    world.mocker.post(requests_mock.ANY, json=body)
    saved = User(json={"id": 7, "name": "a"})
    saved.name = "x"
    saved.save()
    assert saved.json == {"id": 7, "name": "b"}
    replaced = User(json={"id": 7, "name": "a"})
    replaced.save(full=True)
    assert replaced.json == {"id": 7, "name": "b"}
    assert User(id=7).name == "b"
    assert User.create(name="a").json == {"id": 7, "name": "b"}


@row(FULL)
def a_load_answered_with_a_list_is_a_shape_error(world: World) -> None:
    def refreshed() -> User:
        obj = User(json={"id": 7, "name": "a"})
        obj.refresh()
        return obj

    for body in NOT_ONE_OBJECT:
        world.mocker.get(requests_mock.ANY, json=body)
        for read in (
            lambda: User(id=7).name,
            lambda: User(id=7).json,
            lambda: refreshed().name,
        ):
            before = world.count
            with pytest.raises(ResponseShapeError) as caught:
                read()
            error = caught.value
            assert world.count == before + 1
            assert error.response is not None
            assert error.response.json() == body


PREFETCH = "prefetch"

hook_calls: list[Any] = []
hook_results: dict[str, Any] = {}


@json_object
class PUser(Base):
    class_url = "/pusers/"
    id: int

    @classmethod
    def bulk_get_by_pks(cls, pks: set[Any], **kwargs: Any) -> dict[Any, Any]:
        hook_calls.append(set(pks))
        make = hook_results.get("make", lambda pk: cls(json={"id": pk}))
        return {pk: make(pk) for pk in pks}

    @classmethod
    def bulk_get_by_urls(cls, urls: set[Any], **kwargs: Any) -> dict[Any, Any]:
        hook_calls.append(("urls", set(urls)))
        return {}


@json_object
class PAdmin(PUser):
    pass


@json_object
class POther(Base):
    class_url = "/pothers/"
    id: int


@json_object
class PPost(Base):
    class_url = "/pposts/"
    id: int
    owner: PUser
    members: list[PUser]


def prefetched(world: World, *owners: Any) -> list[PPost]:
    hook_calls.clear()
    hook_results.clear()
    world.mocker.get(
        requests_mock.ANY,
        json=[{"id": i, "owner": owner} for i, owner in enumerate(owners, 1)],
    )
    return list(PPost.filter(prefetch=["owner"]))


@row(PREFETCH)
def the_hook_receives_the_keys(world: World) -> None:
    prefetched(world, 7)
    assert hook_calls == [{7}]


@row(PREFETCH)
def parents_share_the_object_of_a_subclass(world: World) -> None:
    hook_calls.clear()
    hook_results.clear()
    hook_results["make"] = lambda pk: PAdmin(json={"id": pk})
    world.mocker.get(
        requests_mock.ANY,
        json=[{"id": 1, "owner": 7}, {"id": 2, "owner": 7}],
    )
    items = PPost.all(prefetch=["owner"])
    assert hook_calls == []
    first, second = items
    assert first.owner is second.owner
    assert isinstance(first.owner, PAdmin)
    assert hook_calls == [{7}]


@row(PREFETCH)
def an_object_of_another_model_from_the_hook_is_refused(
    world: World,
) -> None:
    hook_calls.clear()
    hook_results.clear()
    hook_results["make"] = lambda pk: POther(json={"id": pk})
    world.mocker.get(requests_mock.ANY, json=[{"id": 1, "owner": 7}])
    with pytest.raises(TypeError) as caught:
        list(PPost.filter(prefetch=["owner"]))
    message = str(caught.value)
    for name in ("PUser.bulk_get_by_pks", "PUser", "PPost.owner", "POther"):
        assert name in message
    assert world.count == 1


@row(PREFETCH)
def a_field_named_twice_is_refused(world: World) -> None:
    hook_calls.clear()
    with pytest.raises(ValueError, match=r"owner.*twice"):
        PPost.filter(prefetch=["owner", "owner"])
    assert world.count == 0
    assert hook_calls == []


@row("prefetch")
def a_batch_size_that_no_batch_can_have_is_refused(world: World) -> None:
    world.mocker.get(requests_mock.ANY, json=[{"id": 1, "owner": 7}])
    calls: list[Callable[[], Any]] = [
        lambda: list(PPost.filter(prefetch="owner")),
        lambda: list(PPost.all(prefetch="owner")),
        lambda: PPost.get_page(prefetch="owner"),
        lambda: PPost.get(prefetch="owner"),
    ]
    saved = PPost.prefetch_batch_size
    try:
        for size, exc in (
            (0, ValueError),
            (-1, ValueError),
            (1.5, TypeError),
            (True, TypeError),
            ("2", TypeError),
        ):
            PPost.prefetch_batch_size = size  # type: ignore[assignment]
            for call in calls:
                with pytest.raises(exc, match="prefetch_batch_size of PPost"):
                    call()
        assert world.count == 0
        # An empty prefetch has no batches, so its size is never checked.
        world.mocker.get(requests_mock.ANY, json=[])
        assert list(PPost.all(prefetch=[])) == []
    finally:
        PPost.prefetch_batch_size = saved


@row(PREFETCH)
def each_batch_reads_only_its_own_parents(world: World) -> None:
    saved = PPost.prefetch_batch_size
    try:
        PPost.prefetch_batch_size = 2
        world.mocker.get(
            requests_mock.ANY,
            json=[
                {"id": 1, "owner": 7},
                {"id": 2, "owner": 8},
                {"id": 3, "owner": 7},
            ],
        )
        hook_calls.clear()
        results = iter(PPost.filter(prefetch="owner"))
        assert hook_calls == []
        assert next(results).owner.pk == 7
        assert hook_calls == [{7, 8}]
        assert next(results).owner.pk == 8
        assert hook_calls == [{7, 8}]
        assert [post.owner.pk for post in results] == [7]
        assert hook_calls == [{7, 8}, {7}]
    finally:
        PPost.prefetch_batch_size = saved


SCHEMA = "keys-in-the-json-schema"


@row(SCHEMA)
def the_write_schema_requires_nothing(world: World) -> None:
    for model in (User, Tag, Post):
        assert "required" not in model.json_schema("write")


SUBCLASS = "a-plain-field-given-a-subclasss-value"


@row(SUBCLASS)
def a_form_field_holds_the_plain_value(world: World) -> None:
    world.mocker.post(requests_mock.ANY, json={"id": 9})
    Colored.create(level=Level.HIGH, files={"f": b"x"})
    assert b'name="Level"\r\n\r\n3\r\n' in world.mocker.last_request.body


@row(SUBCLASS)
def a_subclass_is_written_as_its_plain_value_in_a_body(
    world: World,
) -> None:
    world.mocker.post(requests_mock.ANY, json={"id": 9, "Level": 3})
    assert world.body(lambda: Colored.create(level=Level.HIGH), "POST") == {
        "Level": 3
    }
    colored = Colored(json={"id": 1, "Level": 1})
    colored.level = Level.HIGH
    assert world.body(colored.save, "PATCH") == {"Level": 3}


@row(SUBCLASS)
def encode_json_returns_the_plain_value(world: World) -> None:
    encoded = encode_json(Level.HIGH, int)
    assert encoded == 3
    assert type(encoded) is int
