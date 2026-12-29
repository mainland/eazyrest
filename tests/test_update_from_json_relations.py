"""A merge keeps the related objects whose keys the payload leaves as they are.

A load does, and so does a write's response. A change made in place to a
field's own collection, and a pending update of the field, still go.
"""

from __future__ import annotations

import gc
import weakref
from collections.abc import Iterator
from typing import Any, Literal

import pytest
import requests
import requests_mock

from eazyrest import (
    API,
    APIError,
    Client,
    FieldConversionError,
    JSONObject,
    json_object,
)

api = API("https://merge-keys.example/")


@json_object
class Member(JSONObject):
    """A related model."""

    class_url = "/members/"
    id: int
    name: str

    @classmethod
    def bulk_get_by_pks(
        cls, pks: set[Any], *, api: Client | None = None, **kwargs: Any
    ) -> dict[Any, Member]:
        """Load members for a prefetched team.

        Args:
            pks: Primary keys of the members to load.
            api: API to load from, or ``None`` for the model's own.

        Returns:
            The members keyed by primary key.
        """
        members = cls.filter(id__in=sorted(pks), api=api)
        return {member.pk: member for member in members}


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


def team() -> Team:
    """Return a loaded team."""
    return Team(json=BODY)


def test_a_single_relation_keeps_its_unsaved_change() -> None:
    """The payload repeats the relation's JSON, so the object stays."""
    obj = team()
    lead = obj.lead
    assert lead is not None
    lead.name = "edited"
    obj.update_from_json({"lead": {"id": 7, "name": "a"}})
    assert obj.lead is lead
    with requests_mock.Mocker() as mocker:
        mocker.patch("https://merge-keys.example/members/7/", json={})
        lead.save()
        assert mocker.last_request.json() == {"name": "edited"}


def test_a_list_and_a_set_keep_their_objects() -> None:
    """The items of a collection keep their unsaved changes too."""
    obj = team()
    first = obj.members[0]
    guest = next(iter(obj.guests))
    first.name = "edited"
    guest.name = "edited"
    obj.update_from_json(
        {"members": BODY["members"], "guests": BODY["guests"]}
    )
    assert obj.members[0] is first
    assert next(iter(obj.guests)) is guest
    assert first.name == "edited"
    assert guest.name == "edited"


def test_a_payload_that_changes_a_key_gives_new_objects() -> None:
    """A changed key is a new object, whatever the field held."""
    obj = team()
    lead = obj.lead
    first = obj.members[0]
    obj.update_from_json(
        {
            "lead": 8,
            "members": [{"id": 9, "name": "c"}, {"id": 8, "name": "b"}],
        }
    )
    assert obj.lead is not lead
    assert obj.lead is not None
    assert obj.lead.pk == 8
    assert obj.members[0] is not first
    assert [m.pk for m in obj.members] == [9, 8]


def test_a_change_in_place_to_a_collection_is_discarded() -> None:
    """The list is read again from the payload, without the added item."""
    obj = team()
    obj.members.append(Member(json={"id": 10, "name": "d"}))
    obj.update_from_json({"members": BODY["members"]})
    assert [m.pk for m in obj.members] == [7, 8]
    with requests_mock.Mocker() as mocker:
        obj.save()
        assert mocker.call_count == 0


def test_a_pending_update_of_the_field_is_discarded() -> None:
    """The payload is the server's state, so the assigned object goes."""
    obj = team()
    obj.lead = Member(json={"id": 11, "name": "e"})
    obj.update_from_json({"lead": BODY["lead"]})
    assert obj.lead is not None
    assert obj.lead.pk == 7
    with requests_mock.Mocker() as mocker:
        obj.save()
        assert mocker.call_count == 0


def assigned_lead(obj: Team) -> Member:
    """Assign a new lead that has an unsaved change, and return it."""
    lead = Member(json={"id": 11, "name": "e"})
    lead.name = "edited"
    obj.lead = lead
    return lead


def assert_nothing_to_save(obj: Team) -> None:
    """Check that saving the team sends no request."""
    with requests_mock.Mocker() as mocker:
        obj.save()
        assert mocker.call_count == 0


def assert_saves_its_change(member: Member) -> None:
    """Check that the member still sends its unsaved change."""
    with requests_mock.Mocker() as mocker:
        mocker.patch(member.url, json={})
        member.save()
        assert mocker.last_request.json() == {"name": "edited"}


def test_a_payload_that_names_an_assigned_object_keeps_it() -> None:
    """The object and its change stay, and the assignment is not sent."""
    obj = team()
    lead = assigned_lead(obj)
    obj.update_from_json({"lead": 11})
    assert obj.lead is lead
    assert lead.name == "edited"
    assert obj.json["lead"] == 11
    assert_nothing_to_save(obj)
    assert_saves_its_change(lead)


@pytest.mark.parametrize(
    "value",
    [8, None, {"id": 11, "name": "e"}],
    ids=["another-key", "null", "embedded"],
)
def test_a_payload_that_differs_from_an_assignment_replaces_the_object(
    value: int | dict[str, Any] | None,
) -> None:
    """An embedded record is other input than the key that was assigned."""
    obj = team()
    lead = assigned_lead(obj)
    obj.update_from_json({"lead": value})
    assert obj.lead is not lead
    if value is None:
        assert obj.lead is None
    else:
        assert obj.lead is not None
        assert obj.lead.pk == (8 if value == 8 else 11)
    if isinstance(value, dict):
        assert obj.lead is not None
        assert obj.lead.name == "e"
    assert obj.json["lead"] == value
    assert_nothing_to_save(obj)


def test_a_payload_that_names_an_assigned_key_keeps_what_it_read() -> None:
    """The object that was read for the assigned key keeps its change."""
    obj = team()
    obj.lead = 8  # type: ignore[assignment]
    lead = obj.lead
    assert lead is not None
    with requests_mock.Mocker() as mocker:
        mocker.get(lead.url, json={"id": 8, "name": "b"})
        assert lead.name == "b"
    lead.name = "edited"
    obj.update_from_json({"lead": 8})
    assert obj.lead is lead
    assert_nothing_to_save(obj)
    assert_saves_its_change(lead)


@pytest.mark.parametrize("field", ["members", "guests"])
def test_a_payload_that_names_an_assigned_collection_keeps_it(
    field: str,
) -> None:
    """Every assigned item stays, and a set ignores the payload's order."""
    obj = team()
    first = Member(json={"id": 11, "name": "e"})
    second = Member(json={"id": 12, "name": "f"})
    first.name = "edited"
    supplied = [first, second]
    setattr(obj, field, supplied if field == "members" else set(supplied))
    keys = [11, 12] if field == "members" else [12, 11]
    obj.update_from_json({field: keys})
    held = {member.pk: member for member in getattr(obj, field)}
    assert held[11] is first
    assert held[12] is second
    assert obj.json[field] == keys
    assert_nothing_to_save(obj)
    assert_saves_its_change(first)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("members", [11, 13]),
        ("members", [12, 11]),
        ("members", [{"id": 11, "name": "e"}, {"id": 12, "name": "f"}]),
        ("guests", [11, 13]),
        ("guests", [{"id": 11, "name": "e"}, {"id": 12, "name": "f"}]),
    ],
)
def test_a_payload_that_differs_from_an_assigned_collection_replaces_it(
    field: str, value: list[Any]
) -> None:
    """Other members, another order, and records give new objects."""
    obj = team()
    supplied = [
        Member(json={"id": 11, "name": "e"}),
        Member(json={"id": 12, "name": "f"}),
    ]
    setattr(obj, field, supplied if field == "members" else set(supplied))
    obj.update_from_json({field: value})
    held = getattr(obj, field)
    assert all(member is not old for member in held for old in supplied)
    keys = [v["id"] if isinstance(v, dict) else v for v in value]
    if field == "members":
        assert [member.pk for member in held] == keys
    else:
        assert {member.pk for member in held} == set(keys)
    assert obj.json[field] == value
    assert_nothing_to_save(obj)


@pytest.mark.parametrize("payload", [[11], [11, 12]])
def test_a_change_in_place_after_an_assignment_is_discarded(
    payload: list[int],
) -> None:
    """Whether the payload names the assigned keys or those of the edit."""
    obj = team()
    first = Member(json={"id": 11, "name": "e"})
    obj.members = [first]
    obj.members.append(Member(json={"id": 12, "name": "f"}))
    obj.update_from_json({"members": payload})
    assert [member.pk for member in obj.members] == payload
    assert obj.members[0] is not first
    assert_nothing_to_save(obj)


def test_a_payload_that_names_a_change_whose_save_failed_keeps_it() -> None:
    """A change in place that a failed save left pending is compared too."""
    obj = team()
    added = Member(json={"id": 11, "name": "e"})
    added.name = "edited"
    obj.members.append(added)
    with requests_mock.Mocker() as mocker:
        mocker.patch(obj.url, status_code=500)
        with pytest.raises(APIError):
            obj.save()
    obj.update_from_json({"members": [7, 8, 11]})
    assert obj.members[2] is added
    assert_nothing_to_save(obj)
    assert_saves_its_change(added)


@pytest.mark.parametrize("start", ["unloaded", "partial"])
def test_an_assignment_to_an_object_not_loaded_keeps_its_object(
    start: str,
) -> None:
    """The assignment loads the object, and the merge keeps what it holds."""
    obj = Team(id=1)
    if start == "partial":
        obj.update_from_json({"members": [7]})
    with requests_mock.Mocker() as mocker:
        mocker.get(obj.url, json=BODY)
        lead = assigned_lead(obj)
        assert mocker.call_count == 1
    obj.update_from_json({"lead": 11})
    assert obj.lead is lead
    assert_nothing_to_save(obj)
    assert_saves_its_change(lead)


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
@pytest.mark.parametrize("field", ["members", "guests"])
def test_keys_restore_membership_and_keep_matching_children(
    mode: Literal["lazy", "eager"], field: str
) -> None:
    """A no-op assignment discards changes in place to the collection."""
    members = [{"id": 7, "name": "a"}, {"id": 8, "name": "b"}]
    stored = members + members[:1] if field == "members" else members
    obj = Team(json={**BODY, field: stored}, write_mode=mode)
    old = getattr(obj, field)
    child = next(item for item in old if item.pk == 7)
    missing = next(item for item in old if item.pk == 8)
    child.set_write_mode("lazy")
    child.name = "edited"
    extra = Member(json={"id": 10, "name": "extra"})
    if field == "members":
        duplicate = old[2]
        old.remove(missing)
        old.append(extra)
        keys: Any = [7, 8, 7]
    else:
        old.remove(missing)
        old.add(extra)
        keys = {8, 7}

    with requests_mock.Mocker() as mocker:
        mocker.patch("https://merge-keys.example/members/7/", json={})
        setattr(obj, field, keys)
        restored = getattr(obj, field)
        assert restored is not old
        if field == "members":
            assert [item.pk for item in restored] == keys
            assert restored[2] is duplicate
        else:
            assert {item.pk for item in restored} == keys
        assert next(item for item in restored if item.pk == 8).name == "b"
        retained = next(item for item in restored if item.pk == 7)
        assert retained is child
        assert retained.name == "edited"
        obj.save()
        assert mocker.call_count == 0
        retained.save()

    assert mocker.call_count == 1
    assert mocker.last_request.json() == {"name": "edited"}


@pytest.mark.parametrize("mode", ["lazy", "eager"])
def test_explicit_objects_replace_matching_cached_children(
    mode: Literal["lazy", "eager"],
) -> None:
    """Explicit objects with the same keys supply the new cache."""
    obj = Team(json=BODY, write_mode=mode)
    old_lead = obj.lead
    old_members = obj.members
    lead = Member(json={"id": 7, "name": "replacement"})
    members = [lead, Member(json={"id": 8, "name": "replacement"})]

    with requests_mock.Mocker() as mocker:
        obj.lead = lead
        obj.members = members
        assert mocker.call_count == 0

    assert obj.lead is lead
    assert obj.lead is not old_lead
    assert obj.members[0] is members[0]
    assert obj.members[1] is members[1]
    assert obj.members is not old_members


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("edit", ["remove", "reverse"])
def test_keys_restore_embedded_occurrences_to_their_positions(
    mode: Literal["lazy", "eager"], edit: str
) -> None:
    """Keep an edited survivor and restore the missing or moved child."""
    obj = Team(json={**BODY, "members": REPEATED_MEMBERS}, write_mode=mode)
    first = weakref.ref(obj.members[0])
    second = obj.members[1]
    third = obj.members[2]
    if edit == "remove":
        obj.members.pop(0)
        gc.collect()
        assert first() is None
    else:
        obj.members.reverse()
    second.set_write_mode("lazy")
    second.name = "edited"

    with requests_mock.Mocker() as mocker:
        member = mocker.patch("https://merge-keys.example/members/7/", json={})
        obj.members = [7, 7, 9]  # type: ignore[list-item]
        assert obj.members[1] is second
        assert obj.members[2] is third
        if edit == "reverse":
            assert obj.members[0] is first()
        assert [m.name for m in obj.members] == ["first", "edited", "third"]
        assert obj.json["members"] == REPEATED_MEMBERS
        obj.save()
        assert mocker.call_count == 0
        second.save()
        assert mocker.call_count == 1
        assert member.last_request.json() == {"name": "edited"}


def test_explicit_replacement_sets_new_positions_for_repeated_keys() -> None:
    """An explicit child occupies the slot it was assigned."""
    obj = Team(json={**BODY, "members": REPEATED_MEMBERS})
    first, second, third = obj.members
    obj.members = [second, first, third]
    obj.members.pop(0)

    with requests_mock.Mocker() as mocker:
        obj.members = [7, 7, 9]  # type: ignore[list-item]
        assert obj.members[0] is not first
        assert obj.members[0] is not second
        assert obj.members[0].name == "first"
        assert obj.members[1] is first
        assert obj.members[2] is third
        obj.save()
        assert mocker.call_count == 0


def test_queued_changes_set_new_positions_for_repeated_keys() -> None:
    """A failed save leaves the queued order as the working order."""
    obj = Team(json={**BODY, "members": REPEATED_MEMBERS})
    first, second, third = obj.members
    first.name = "edited first"
    obj.members[:] = [third, second, first]

    with requests_mock.Mocker() as mocker:
        url = "https://merge-keys.example/teams/1/"
        patch = mocker.patch(url, status_code=503)
        with pytest.raises(requests.HTTPError, match="503"):
            obj.save()
        assert patch.last_request.json() == {"members": [9, 7, 7]}
        assert obj.json["members"] == [9, 7, 7]

        obj.members.pop(1)
        obj.members = [9, 7, 7]  # type: ignore[list-item]
        assert obj.members[0] is third
        assert obj.members[1] is not first
        assert obj.members[1] is not second
        assert obj.members[1].pk == 7
        assert obj.members[2] is first
        assert obj.members[2].name == "edited first"
        assert mocker.call_count == 1

        patch = mocker.patch(url, json={})
        obj.save()
        obj.save()
        assert patch.call_count == 1
        assert patch.last_request.json() == {"members": [9, 7, 7]}


def test_a_shared_object_is_retained_once_per_surviving_occurrence() -> None:
    """Use the first stored position when only one occurrence remains."""
    obj = Team(json={**BODY, "members": REPEATED_MEMBERS})
    first, _, third = obj.members
    obj.members = [first, first, third]
    obj.members.pop(0)

    with requests_mock.Mocker() as mocker:
        obj.members = [7, 7, 9]  # type: ignore[list-item]
        assert obj.members[0] is first
        assert obj.members[1] is not first
        assert obj.members[1].name == "second"
        assert obj.members[2] is third
        obj.save()
        assert mocker.call_count == 0


def test_changed_embedded_json_replaces_repeated_occurrences() -> None:
    """The new payload supplies the original of each occurrence."""
    obj = Team(json={**BODY, "members": REPEATED_MEMBERS})
    old_first, old_second, third = obj.members
    obj.update_from_json(
        {"members": [{"id": 7, "name": "new first"}, *REPEATED_MEMBERS[1:]]}
    )
    new_first, new_second, new_third = obj.members
    assert new_first is not old_first
    assert new_second is not old_second
    assert new_third is not third
    obj.members.pop(0)

    with requests_mock.Mocker() as mocker:
        obj.members = [7, 7, 9]  # type: ignore[list-item]
        assert obj.members[0].name == "new first"
        assert obj.members[1] is new_second
        assert obj.members[2] is new_third
        obj.save()
        assert mocker.call_count == 0


def test_prefetched_and_embedded_occurrences_share_a_key() -> None:
    """Repeated bare keys share a prefetched child around an embedded one."""
    with requests_mock.Mocker() as mocker:
        mocker.get(
            "https://merge-keys.example/teams/",
            json=[{**BODY, "members": [7, REPEATED_MEMBERS[1], 7]}],
        )
        mocker.get(
            "https://merge-keys.example/members/",
            json=[{"id": 7, "name": "prefetched"}],
        )
        (obj,) = Team.filter(prefetch="members")
        prefetched, embedded, again = obj.members
        assert again is prefetched
        assert embedded is not prefetched

        obj.members.pop(0)
        obj.members = [7, 7, 7]  # type: ignore[list-item]
        assert obj.members[0] is prefetched
        assert obj.members[1] is embedded
        assert obj.members[2] is prefetched
        obj.save()
        assert mocker.call_count == 2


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


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("bare_index", [0, 1])
def test_no_op_keys_restore_an_occurrence_after_a_varying_assignment(
    mode: Literal["lazy", "eager"], bare_index: int
) -> None:
    """A later iteration cannot displace a child at another position."""

    class Members(list[Member | int]):
        reads = 0

        def __iter__(self) -> Iterator[Member | int]:
            self.reads += 1
            if self.reads >= 3:
                items = self[:]
                items[bare_index] = 7
                return iter(items)
            return super().__iter__()

    obj = Team(json={**BODY, "members": REPEATED_MEMBERS}, write_mode=mode)
    supplied = Members(obj.members)
    survivor_index = 1 - bare_index
    survivor = obj.members[survivor_index]
    survivor.set_write_mode("lazy")
    survivor.name = "edited"

    with requests_mock.Mocker() as mocker:
        obj.members = supplied  # type: ignore[assignment]
        obj.members.pop(bare_index)
        obj.members = [7, 7, 9]  # type: ignore[list-item]
        assert obj.members[survivor_index] is survivor
        assert obj.members[bare_index] is not survivor
        assert (
            obj.members[bare_index].name
            == REPEATED_MEMBERS[bare_index]["name"]
        )
        assert obj.json["members"] == REPEATED_MEMBERS
        obj.save()
        assert mocker.call_count == 0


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


@pytest.mark.parametrize("source", ["direct", "load", "save"])
@pytest.mark.parametrize("field", ["lead", "members", "guests"])
def test_embedded_relation_with_a_float_key_invalidates_the_cache(
    source: str, field: str
) -> None:
    """An embedded integer key and the equal float name different states."""
    key = 9 if field == "guests" else 7
    name = "c" if field == "guests" else "a"
    obj = Team(id=1) if source == "load" else team()
    if source == "load":
        obj.update_from_json({field: BODY[field]})
    cached = getattr(obj, field)
    assert cached is not None
    item = {"id": float(key), "name": name}
    raw = item if field == "lead" else [item]
    if field == "members":
        raw = [item, BODY["members"][1]]
    payload = {"id": 1, field: raw}

    with requests_mock.Mocker() as mocker:
        if source == "direct":
            obj.update_from_json(payload)
        elif source == "load":
            full = {**BODY, **payload}
            mocker.get(obj.url, json=full)
            if field == "lead":
                assert [member.id for member in obj.members] == [7, 8]
            else:
                assert obj.lead is not None
            assert obj.json == full
        else:
            mocker.patch(obj.url, json=payload)
            if field == "guests":
                obj.lead = Member(id=8)
            else:
                obj.guests = {Member(id=8)}
            obj.save()

        with pytest.raises(
            FieldConversionError, match="key must be a JSON int"
        ):
            getattr(obj, field)
