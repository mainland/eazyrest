"""Server-maintained fields on model instances and in creation requests."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import API, JSONObject, json_object


class ModelBase(JSONObject):
    """Models served by the test API."""


ModelBase.register_api(API("https://mocked.example/"))


@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"read_only": {"nope"}}, "names \\['nope'\\]"),
        (
            {"read_only": {"name"}, "write_only": {"name"}},
            "both read-only and write-only",
        ),
    ],
)
def test_read_only_must_name_a_field_that_is_not_write_only(
    options: dict[str, Any], match: str
) -> None:
    """``read_only`` must name fields of the class that are not write-only.

    Args:
        options: Options for ``json_object()``.
        match: Pattern that the ``ValueError`` message should match.
    """
    with pytest.raises(ValueError, match=match):

        @json_object(**options)
        class Broken(ModelBase):
            id: int
            name: str


def test_redeclared_field_inherits_read_only() -> None:
    """A redeclared field stays read-only unless ``read_only=`` says not."""

    @json_object(read_only={"created"})
    class Stamped(ModelBase):
        class_url = "/stamped/"

        id: int
        created: str

    @json_object
    class Inherits(Stamped):
        created: str

    @json_object(read_only=set())
    class Clears(Stamped):
        created: str

    with pytest.raises(AttributeError, match="read-only"):
        Inherits(json={"id": 1, "created": "a"}).created = "x"
    clears = Clears(json={"id": 1, "created": "a"}, write_mode="lazy")
    clears.created = "x"
    assert clears._pending_updates == {"created": "x"}


def test_read_only_value_changed_in_place_is_not_sent(
    requests_mock: Any,
) -> None:
    """A read-only value changed in place does not block later writes.

    It used to be queued, and then every ``save()`` raised
    ``AttributeError``, whatever else it sent.
    """

    @json_object(read_only={"tags"})
    class Tagged(ModelBase):
        class_url = "/tagged/"

        id: int
        title: str
        tags: list[str]

    patch = requests_mock.patch(
        "https://mocked.example/tagged/1/", status_code=204
    )
    tagged = Tagged(json={"id": 1, "title": "old", "tags": ["a"]})

    tagged.tags.append("b")
    tagged.save()
    tagged.title = "new"
    tagged.save()

    assert patch.call_count == 1
    assert patch.last_request.json() == {"title": "new"}


@json_object(
    read_only={"id", "stamp"},
    field_map={"id": "recordId"},
    write_map={"id": "inputId"},
)
class Record(ModelBase):
    """A server-keyed record with a computed stamp."""

    class_url = "/records/"
    id: int
    name: str
    stamp: int


@pytest.mark.parametrize("name", ["id", "pk", "recordId", "inputId", "stamp"])
def test_creation_refuses_server_fields(name: str, requests_mock: Any) -> None:
    """Each name for the server's key has the same write policy."""
    with pytest.raises(AttributeError, match="is read-only"):
        Record.create(fields={name: 7})
    assert not requests_mock.called


def test_server_fields_are_readable_and_load_by_key(
    requests_mock: Any,
) -> None:
    """The initial key identifies the resource whose fields are read."""
    server = {"recordId": 7, "name": "old", "stamp": 2}
    requests_mock.get("https://mocked.example/records/7/", json=server)
    record = Record(id=7)
    assert record.pk == 7
    assert record.stamp == 2
    assert record.json == server
    with pytest.raises(AttributeError, match=r"Record\.stamp is read-only"):
        record.stamp = 3
    assert requests_mock.call_count == 1


def test_a_refused_keyword_after_a_good_one_sends_nothing(
    requests_mock: Any,
) -> None:
    """An eager constructor validates its keywords before the first write."""
    with pytest.raises(AttributeError, match=r"Record\.stamp is read-only"):
        Record(id=7, name="new", stamp=2, write_mode="eager")
    assert not requests_mock.called


def test_server_can_assign_a_read_only_key_on_creation(
    requests_mock: Any,
) -> None:
    """Fields in the server's response are available on the created object."""
    post = requests_mock.post(
        "https://mocked.example/records/", json={"recordId": 7, "stamp": 4}
    )
    record = Record.create(name="new")
    assert record.pk == 7
    assert record.stamp == 4
    assert post.last_request.json() == {"name": "new"}
