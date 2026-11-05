"""Model fields with separate read and write keys."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import API, JSONObject, WriteMode, json_object


class ModelBase(JSONObject):
    """Models served by the test API."""


ModelBase.register_api(API("https://example.com/v1/"))


@json_object
class User(ModelBase):
    """Owner returned under a nested read key."""

    class_url = "/users/"
    id: int
    name: str


@json_object(write_map={"owner": "owner_id"})
class Chore(ModelBase):
    """Model whose relation is read nested and written as a primary key."""

    class_url = "/chores/"

    id: int
    title: str
    owner: User


CHORE_JSON = {"id": 1, "title": "t", "owner": {"id": 2, "name": "Ada"}}


@pytest.mark.parametrize("write_mode", ["lazy", "eager"])
@pytest.mark.parametrize("respond", [True, False])
def test_write_map_sends_a_field_under_its_write_key(
    requests_mock: Any, write_mode: WriteMode, respond: bool
) -> None:
    """A mapped field is read from its key and written under another.

    Args:
        write_mode: Write mode of the chore.
        respond: Whether the server answers with the object or no content.
    """
    if respond:
        patch = requests_mock.patch(
            "https://example.com/v1/chores/1/",
            json={**CHORE_JSON, "owner": {"id": 3, "name": "Bob"}},
        )
    else:
        patch = requests_mock.patch(
            "https://example.com/v1/chores/1/", status_code=204
        )
    chore = Chore(json=CHORE_JSON, write_mode=write_mode)
    assert chore.owner.name == "Ada"
    bob = User(id=3)

    chore.owner = bob
    chore.save()

    assert patch.last_request.json() == {"owner_id": 3}
    assert "owner_id" not in chore.json
    if respond:
        assert chore.json["owner"] == {"id": 3, "name": "Bob"}
        assert chore.owner.name == "Bob"
    else:
        assert chore.json["owner"] == 3
        assert chore.owner is bob
    assert requests_mock.call_count == 1


def test_write_map_applies_to_creation(
    requests_mock: Any,
) -> None:
    """Creation sends the write key and reads the nested response."""
    post = requests_mock.post(
        "https://example.com/v1/chores/", json=CHORE_JSON
    )

    chore = Chore.create(title="t", owner=User(id=2))

    assert post.last_request.json() == {"title": "t", "owner_id": 2}
    assert chore.owner.name == "Ada"


@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"write_map": {"nope": "x"}}, "maps \\['nope'\\]"),
        ({"write_map": {"name": "title"}}, "both written under"),
    ],
)
def test_write_map_must_name_fields_and_distinct_keys(
    options: dict[str, Any], match: str
) -> None:
    """``write_map`` names fields, and no two fields share a write key.

    Args:
        options: Options for ``json_object()``.
        match: Pattern that the ``ValueError`` message should match.
    """
    with pytest.raises(ValueError, match=match):

        @json_object(**options)
        class Broken(ModelBase):
            id: int
            name: str
            title: str


def test_create_rejects_colliding_write_names(requests_mock: Any) -> None:
    """Mapped fields and raw wire names must not overwrite one another."""
    with pytest.raises(TypeError, match="owner_id"):
        Chore.create(owner=User(id=2), owner_id=3)

    assert not requests_mock.called


def test_redeclared_fields_keep_their_options() -> None:
    """Narrowing or repeating an annotation preserves its wire policy."""

    @json_object(
        field_map={"owner": "user"},
        write_map={"owner": "user_id"},
        write_only={"password"},
    )
    class Parent(ModelBase):
        id: int
        owner: User
        password: str

    @json_object
    class Child(Parent):
        owner: User
        password: str

    child = Child(json={"id": 1, "user": 2, "password": "dummy"})

    assert child.owner.pk == 2
    assert Child.owner.json_field == "user"  # type: ignore[attr-defined]
    assert Child.owner.write_field == "user_id"  # type: ignore[attr-defined]
    assert "password" not in child.json
    with pytest.raises(AttributeError, match="write-only"):
        _ = child.password


def test_mapped_write_only_field_is_created_under_its_write_key(
    requests_mock: Any,
) -> None:
    """Creation sends a mapped write-only value but never keeps it."""

    @json_object(write_only={"password"}, write_map={"password": "secret"})
    class Account(ModelBase):
        class_url = "/accounts/"

        id: int
        name: str
        password: str

    post = requests_mock.post(
        "https://example.com/v1/accounts/",
        json={"id": 1, "name": "Ada", "secret": "echo", "password": "echo"},
    )

    account = Account.create(name="Ada", password="dummy")

    assert post.last_request.json() == {"name": "Ada", "secret": "dummy"}
    assert "password" not in account.json
    with pytest.raises(AttributeError, match="write-only"):
        _ = account.password


@pytest.mark.parametrize("registered", [False, True])
def test_field_named_api_is_rejected_before_or_after_registration(
    registered: bool,
) -> None:
    """A field named ``api`` raises ``ValueError`` in either order.

    Args:
        registered: Whether an API is registered before the class is decorated.
    """

    class Base(JSONObject):
        """Base class of the model, with or without an API."""

    if registered:
        Base.register_api(API("https://api.example.com/"))

    with pytest.raises(ValueError, match="field_map"):

        @json_object
        class Service(Base):
            """Model with a field that would replace ``JSONObject.api``."""

            class_url = "/services/"

            id: int
            api: str  # type: ignore[assignment, misc]


def test_redeclared_field_can_replace_its_write_key() -> None:
    """A new write key on a subclass leaves the base's key intact."""

    @json_object(write_map={"owner": "user"})
    class Child(Chore):
        owner: User

    assert Child.owner.write_field == "user"  # type: ignore[attr-defined]
    assert Chore.owner.write_field == "owner_id"  # type: ignore[attr-defined]


def test_full_save_puts_every_field(requests_mock: Any) -> None:
    """``save(full=True)`` sends the whole object, encoded for writing."""
    put = requests_mock.put(
        "https://example.com/v1/chores/1/",
        json={**CHORE_JSON, "title": "new"},
    )
    chore = Chore(json=CHORE_JSON)

    chore.title = "new"
    chore.save(full=True)

    assert put.last_request.json() == {"id": 1, "title": "new", "owner_id": 2}
    assert chore.title == "new"
    assert chore._pending_updates == {}
