"""A merge keeps the related objects whose keys the payload leaves as they are.

A load does, and so does a write's response. A change made in place to a
field's own collection, and a pending update of the field, still go.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Literal

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

api = API("https://merge-keys.example/")


@json_object
class Member(JSONObject):
    """A related model."""

    class_url = "/members/"
    id: int
    name: str


@json_object
class Team(JSONObject):
    """A model with a single relation, a list, and a set."""

    class_url = "/teams/"
    id: int
    lead: Member | None
    members: list[Member]
    guests: set[Member]


Member.register_api(api)
Team.register_api(api)

BODY: dict[str, Any] = {
    "id": 1,
    "lead": {"id": 7, "name": "a"},
    "members": [{"id": 7, "name": "a"}, {"id": 8, "name": "b"}],
    "guests": [{"id": 9, "name": "c"}],
}

REPEATED_MEMBERS = [
    {"id": 7, "name": "first"},
    {"id": 7, "name": "second"},
    {"id": 9, "name": "third"},
]


@pytest.mark.parametrize("mode", ["lazy", "eager"])
def test_a_single_relation_assigned_its_key_keeps_the_loaded_child(
    mode: Literal["lazy", "eager"],
) -> None:
    """A child's own edit remains accessible after a no-op assignment."""
    obj = Team(json=BODY, write_mode=mode)
    lead = obj.lead
    assert lead is not None
    lead.set_write_mode("lazy")
    lead.name = "edited"

    with requests_mock.Mocker() as mocker:
        mocker.patch("https://merge-keys.example/members/7/", json={})
        obj.lead = 7  # type: ignore[assignment]
        assert obj.lead is lead
        assert obj.lead.name == "edited"
        assert mocker.call_count == 0
        obj.lead.save()

    assert mocker.call_count == 1
    assert mocker.last_request.json() == {"name": "edited"}


@pytest.mark.parametrize("mode", ["lazy", "eager"])
def test_ordered_assignment_keeps_the_children_it_encodes(
    mode: Literal["lazy", "eager"],
) -> None:
    """The write and the cached collection come from the same iteration."""

    class Members(list[Member | int]):
        reads = 0

        def __iter__(self) -> Iterator[Member | int]:
            self.reads += 1
            if self.reads >= 3:
                return iter((7, Member(id=8)))
            return super().__iter__()

    obj = Team(json=BODY, write_mode=mode)
    first, second = Member(id=7), Member(id=7)
    supplied = Members([first, second])
    with requests_mock.Mocker() as mocker:
        patch = mocker.patch(
            "https://merge-keys.example/teams/1/", status_code=204
        )
        obj.members = supplied  # type: ignore[assignment]
        assert obj.members[0] is first
        assert obj.members[1] is second
        obj.save()

    assert supplied.reads == 1
    assert patch.call_count == 1
    assert patch.last_request.json() == {"members": [7, 7]}


def test_ordered_assignment_accepts_a_one_shot_iterator() -> None:
    """An iterator supplies the keys without replacing the cached children."""
    obj = Team(json={**BODY, "members": REPEATED_MEMBERS})
    before = obj.members[:]

    with requests_mock.Mocker() as mocker:
        obj.members = iter(before)  # type: ignore[assignment]
        assert all(
            member is original
            for member, original in zip(obj.members, before, strict=True)
        )
        obj.save()
        assert mocker.call_count == 0


@json_object(pk="badge")
class BadgeMember(Member):
    """A subclass that identifies a different resource by its badge."""

    badge: int


@json_object
class RegisteredMember(Member):
    """A subclass that keeps its parent's primary key."""


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("compatible", [True, False])
def test_assigning_keys_retains_only_children_with_the_declared_key(
    mode: Literal["eager", "lazy"], compatible: bool
) -> None:
    """Recover the stored child if a local replacement has another key."""
    obj = Team(json=BODY, write_mode=mode)
    replacement = (
        RegisteredMember(json={"id": 7, "name": "replacement"})
        if compatible
        else BadgeMember(json={"id": 99, "badge": 7, "name": "replacement"})
    )
    obj.members[0] = replacement

    with requests_mock.Mocker() as mocker:
        setattr(obj, "members", [7, 8])  # noqa: B010
        if compatible:
            assert obj.members[0] is replacement
        else:
            assert type(obj.members[0]) is Member
            assert obj.members[0].name == "a"
        obj.save()
        assert mocker.call_count == 0
