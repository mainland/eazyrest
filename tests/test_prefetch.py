"""Exercise related lookups on collection and detail responses."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from eazyrest import (
    API,
    Client,
    JSONObject,
    ResponseShapeError,
    Results,
    WriteMode,
    json_object,
)
from eazyrest._models import _api_registry


class Base(JSONObject):
    """Resources on the mock service."""


api = API("https://bulk.example/")
Base.register_api(api)


@json_object(pk="slug")
class Member(Base):
    """Member with a case-sensitive textual key."""

    class_url = "/members/"
    slug: str
    name: str

    @classmethod
    def bulk_get_by_pks(
        cls, pks: set[Any], *, api: Client, **kwargs: Any
    ) -> dict[Any, Member]:
        """Load all the distinct member keys in one GET."""
        response = api.get(cls.class_url, params={"slug": sorted(pks)})
        return {
            i: cls(json=item, api=api)
            for i, item in enumerate(response.json())
        }


@json_object(field_map={"lead": "owner"})
class Group(Base):
    """Group whose lead is stored under its wire name."""

    class_url = "/groups/"
    id: int
    lead: Member
    members: list[Member]


@pytest.mark.parametrize("prefetch", [None, "lead"])
@pytest.mark.parametrize("item", [1, "ab", [["id", 1]]])
def test_collection_items_must_be_objects(
    requests_mock: Any, prefetch: str | None, item: Any
) -> None:
    """A collection cannot coerce a scalar or pairs into a resource.

    Args:
        prefetch: Whether to prefetch a related field.
        item: Malformed collection member.
    """
    requests_mock.get("https://bulk.example/groups/", json=[item])

    with pytest.raises(ResponseShapeError):
        list(Group.filter(prefetch=prefetch))


def test_prefetch_matches_returned_members_by_their_own_keys(
    requests_mock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One bulk GET serves repeated keys, and missing children load lazily."""
    requests_mock.get(
        "https://bulk.example/groups/",
        json=[
            {"id": 1, "owner": "A"},
            {"id": 2, "owner": "A"},
            {"id": 3, "owner": "a"},
        ],
    )
    bulk = requests_mock.get(
        "https://bulk.example/members/", json=[{"slug": "A", "name": "Ada"}]
    )
    detail = requests_mock.get(
        "https://bulk.example/members/a/", json={"slug": "a", "name": "Ann"}
    )
    groups = Group.filter(prefetch=["lead"])
    assert requests_mock.call_count == 1
    with monkeypatch.context() as temporary:
        temporary.setitem(
            _api_registry, Group, API("https://unrelated.example/")
        )
        first, second, third = groups
    assert parse_qs(urlsplit(bulk.last_request.url).query) == {
        "slug": ["A", "a"]
    }
    assert bulk.call_count == 1
    assert first.lead is second.lead
    assert first.lead.name == "Ada"
    assert third.lead.name == "Ann"
    assert detail.call_count == 1


def test_embedded_missing_null_and_malformed_collections_skip_bulk_lookup(
    requests_mock: Any,
) -> None:
    """Only bare keys in a collection need the bulk hook."""
    requests_mock.get(
        "https://bulk.example/groups/",
        json=[
            {"id": 1},
            {"id": 2, "members": None},
            {"id": 3, "members": "invalid"},
            {"id": 4, "members": [{"slug": "old", "name": "Older"}]},
        ],
    )
    _, null, malformed, embedded = Group.all(prefetch=["members"])
    assert getattr(null, "members") is None  # noqa: B009
    with pytest.raises(TypeError, match="collection"):
        _ = malformed.members
    assert embedded.members[0].name == "Older"
    assert requests_mock.call_count == 1


def test_assigning_or_refreshing_a_prefetched_field_drops_its_old_child(
    requests_mock: Any,
) -> None:
    """A queued assignment and a fresh response use their own relation."""
    requests_mock.get(
        "https://bulk.example/groups/", json=[{"id": 1, "owner": "old"}]
    )
    requests_mock.get(
        "https://bulk.example/members/", json=[{"slug": "old", "name": "Ada"}]
    )
    group = Group.get(prefetch=["lead"])
    old = group.lead
    group.lead = Member(slug="new")
    assert group.lead.pk == "new"
    requests_mock.get(
        "https://bulk.example/groups/1/", json={"id": 1, "owner": "old"}
    )
    group.refresh()
    assert group.lead is not old
    assert group.lead.pk == "old"


def test_a_bulk_hook_cannot_supply_an_unrelated_model(
    requests_mock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The error names both the hook and the field that used it."""

    def wrong_model(*args: Any, **kwargs: Any) -> dict[int, Group]:
        return {1: Group(id=1)}

    monkeypatch.setattr(Member, "bulk_get_by_pks", classmethod(wrong_model))
    requests_mock.get(
        "https://bulk.example/groups/", json=[{"id": 1, "owner": "one"}]
    )
    with pytest.raises(
        TypeError, match=r"Member\.bulk_get_by_pks.*Group\.lead"
    ):
        list(Group.filter(prefetch=["lead"]))


def test_unresolved_key_is_checked_before_the_parent_request(
    requests_mock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later definition allows the same parent query to be retried."""
    late: Any = json_object(
        type("Late", (Member,), {"__annotations__": {"id": "LaterKey"}}),
        pk="id",
    )
    parent: Any = json_object(
        type(
            "Parent",
            (Base,),
            {
                "class_url": "/groups/",
                "__annotations__": {"id": int, "child": late},
            },
        )
    )
    with pytest.raises(NameError, match="LaterKey"):
        parent.filter(prefetch=["child"])
    assert requests_mock.call_count == 0
    monkeypatch.setitem(globals(), "LaterKey", int)
    requests_mock.get("https://bulk.example/groups/", json=[])
    assert list(parent.filter(prefetch=["child"])) == []


def test_an_override_can_delegate_conversion_of_a_prefetched_field(
    requests_mock: Any,
) -> None:
    """Delegating to the ordinary conversion hook uses the loaded child."""
    seen: list[Any] = []

    class CustomGroup(Group):
        def from_json(self, value: Any, ty: type[Any]) -> Any:
            seen.append(value)
            return super().from_json(value, ty)

    requests_mock.get(
        "https://bulk.example/groups/", json=[{"id": 1, "owner": "x"}]
    )
    requests_mock.get(
        "https://bulk.example/members/", json=[{"slug": "x", "name": "Ada"}]
    )
    assert CustomGroup.get(prefetch=["lead"]).lead.name == "Ada"
    assert seen == ["x"]


def test_a_query_without_prefetch_keeps_the_existing_override_arguments(
    requests_mock: Any,
) -> None:
    """An existing query and conversion override can still use no keywords."""

    class CustomGroup(Group):
        @classmethod
        def filter(
            cls, url: str | None = None, **kwargs: Any
        ) -> Results[CustomGroup]:
            assert kwargs == {}
            return Results(list(super().filter(url)))

        def from_json(self, value: Any, ty: type[Any]) -> Any:
            return super().from_json(value, ty)

    requests_mock.get(
        "https://bulk.example/groups/", json=[{"id": 1, "owner": "x"}]
    )
    assert CustomGroup.get().lead.pk == "x"
    assert next(iter(CustomGroup.all())).id == 1


def test_nested_conversion_restores_the_prefetched_field_after_failure(
    requests_mock: Any,
) -> None:
    """A nested conversion on the same parent cannot consume its lead."""

    class GroupWithFallback(Group):
        def from_json(self, value: Any, ty: type[Any]) -> Any:
            if ty == list[Member]:
                raise ValueError("cannot convert members")
            if ty is Member:
                with pytest.raises(ValueError, match="cannot convert"):
                    _ = self.members
            return super().from_json(value, ty)

    requests_mock.get(
        "https://bulk.example/groups/",
        json=[{"id": 1, "owner": "x", "members": ["x"]}],
    )
    requests_mock.get(
        "https://bulk.example/members/", json=[{"slug": "x", "name": "Ada"}]
    )
    group = GroupWithFallback.get(prefetch=["lead"])
    assert group.lead.name == "Ada"
    assert group.create_related("x", Member) is not group.lead
    assert requests_mock.call_count == 2


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("prefetch", [None, "lead"])
def test_related_assignment_uses_the_parent_write_mode(
    requests_mock: Any,
    monkeypatch: pytest.MonkeyPatch,
    mode: WriteMode,
    prefetch: str | None,
) -> None:
    """Fetching a child in bulk preserves when an assignment sends PATCH."""
    opposite: WriteMode = "eager" if mode == "lazy" else "lazy"
    service = API("https://bulk.example/", default_write_mode=mode)
    monkeypatch.setitem(_api_registry, Group, service)

    def members(
        cls: type[Member], keys: set[Any], *, api: API
    ) -> dict[Any, Member]:
        return {
            key: cls(
                json={"slug": key, "name": "Ada"}, api=api, write_mode=opposite
            )
            for key in keys
        }

    monkeypatch.setattr(Member, "bulk_get_by_pks", classmethod(members))
    requests_mock.get(
        "https://bulk.example/groups/",
        json=[{"id": 1, "owner": "x"}, {"id": 2, "owner": "x"}],
    )
    requests_mock.get(
        "https://bulk.example/members/x/", json={"slug": "x", "name": "Ada"}
    )
    patch = requests_mock.patch(
        "https://bulk.example/members/x/", json={"slug": "x", "name": "Grace"}
    )
    first, second = Group.all(prefetch=prefetch)
    child = first.lead
    if prefetch:
        second.set_write_mode(opposite)
        assert second.lead is child
    assert child.write_mode == mode
    child.name = "Grace"
    assert patch.call_count == (1 if mode == "eager" else 0)
    child.save()
    assert patch.call_count == 1
    assert patch.last_request.json() == {"name": "Grace"}


@json_object
class GroupWithDeputy(Base):
    """A group whose deputy and list of members may both be null."""

    class_url = "/groups/"
    id: int
    deputy: Member | None
    members: None | list[Member]  # noqa: RUF036


def test_optional_relations_use_the_same_keys_for_reads_writes_and_prefetch(
    requests_mock: Any,
) -> None:
    """Both orders of an optional union use the declared relation."""
    requests_mock.get(
        "https://bulk.example/groups/",
        json=[
            {"id": 1, "deputy": "a", "members": ["a"]},
            {"id": 2, "deputy": None, "members": None},
        ],
    )
    requests_mock.get(
        "https://bulk.example/members/", json=[{"slug": "a", "name": "Ada"}]
    )
    full, empty = GroupWithDeputy.filter(prefetch=["deputy", "members"])
    assert full.deputy is not None
    assert full.deputy.name == "Ada"
    assert full.members is not None
    assert [m.name for m in full.members] == ["Ada"]
    assert empty.deputy is None
    assert empty.members is None
    patch = requests_mock.patch(
        "https://bulk.example/groups/1/",
        json={"id": 1, "deputy": "b", "members": None},
    )
    full.deputy = Member(slug="b")
    full.members = None
    full.save()
    assert patch.last_request.json() == {"deputy": "b", "members": None}


@pytest.mark.parametrize("override", [False, True])
@pytest.mark.parametrize("scoped", [False, True])
def test_prefetch_passes_the_query_api_to_bulk_lookup(
    requests_mock: Any, override: bool, scoped: bool
) -> None:
    """Bulk lookup uses the query client and its result keeps the override."""
    selected = API("https://selected.example/") if override else None
    client = api if selected is None else selected
    requests_mock.get(
        client.resolve_url("/groups/"), json=[{"id": 1, "owner": "a"}]
    )
    bulk = requests_mock.get(
        client.resolve_url("/members/"), json=[{"slug": "a", "name": "Ada"}]
    )
    options = {"timeout": 3} if scoped else None
    group = Group.get(api=selected, prefetch="lead", request_options=options)
    expected = 3 if scoped else client.timeout
    assert [req.timeout for req in requests_mock.request_history] == [
        expected,
        expected,
    ]
    assert group._api_override is selected
    assert group.lead.name == "Ada"
    assert group.lead._api_override is selected
    assert bulk.call_count == 1
