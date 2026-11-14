"""Cache retention follows raw field inputs and relation reads."""

import struct
import subprocess
import sys
from collections import deque
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

import pytest
import requests_mock

from eazyrest import (
    API,
    Client,
    Conversion,
    FieldConversionError,
    JSONObject,
    json_object,
)

ROOT = "https://cache.example/"
URL = ROOT + "parents/1/"


API_ROOT = "https://cache.example/"
PARENT_URL = f"{API_ROOT}parents/1/"
CHILD_URL = f"{API_ROOT}children/7/"


@dataclass(frozen=True)
class WireKind:
    """The type of the raw input supplied to a decoder."""

    name: str


@json_object
class Child(JSONObject):
    """A related object with observable raw and converted fields."""

    class_url = "children/"
    conversions: ClassVar[dict[type[WireKind], Conversion]] = {
        WireKind: Conversion(
            decode=lambda value, _: WireKind(type(value).__name__),
            encode=lambda value, _: 7 if value.name == "int" else 7.0,
        ),
    }
    id: int
    name: str
    raw: Any
    decoded: WireKind


@json_object
class Parent(JSONObject):
    """A model combining ordinary fields and keyed relations."""

    class_url = "parents/"
    id: int
    name: str
    raw: Any
    child: Child
    many: list[Child]
    members: set[Child]


def parent_from(
    *, mode: Literal["lazy", "eager"] = "lazy", **fields: Any
) -> Parent:
    """Construct a partial set of fields with the same loaded parent key."""
    return Parent(
        json={"id": 1, "name": "old", **fields},
        api=API(API_ROOT),
        write_mode=mode,
    )


def save_cyclic_field(kind: str) -> None:
    """Save a scalar while the retained caller data still contains a cycle."""
    items: list[Any] = []
    items.append(items)
    if kind == "ordinary":
        parent = parent_from(raw=items, child={"id": 7})
    else:
        parent = parent_from(child={"id": 7, "raw": items})
    child = parent.child
    with requests_mock.Mocker() as http:
        http.patch(PARENT_URL, status_code=204)
        parent.name = "new"
        parent.save()
        assert http.call_count == 1
        assert http.last_request.json() == {"name": "new"}
    assert parent.name == "new"
    assert parent.child is child
    stored = (
        parent.json["raw"] if kind == "ordinary" else parent.child.json["raw"]
    )
    assert stored[0] is stored


@pytest.mark.parametrize("kind", ["ordinary", "embedded"])
def test_scalar_patch_returns_with_an_unchanged_cycle(kind: str) -> None:
    """Bound a regression that can hang after the mocked write succeeds."""
    subprocess.run(
        [sys.executable, __file__, kind],
        check=True,
        capture_output=True,
        timeout=10,
    )


@pytest.mark.parametrize("shared", [False, True])
def test_patch_replaces_changed_aliases_in_an_ordinary_field(
    shared: bool,
) -> None:
    """A merge hook may split or join two references in a field's raw graph."""

    @json_object
    class Joined(Parent):
        """Restore a shared list from a response that carries two entries."""

        def merge_response(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            result = super().merge_response(*args, **kwargs)
            if shared:
                result["raw"][1] = result["raw"][0]
            return result

    first: list[Any] = []
    second = [] if shared else first
    parent = Joined(
        json={"id": 1, "name": "old", "raw": [first, second]},
        api=API(API_ROOT),
    )
    previous = parent.raw
    assert (previous[0] is previous[1]) is not shared
    with requests_mock.Mocker() as http:
        http.patch(PARENT_URL, json={"raw": [[], []]})
        parent.name = "new"
        parent.save()
    current = parent.raw
    assert (current[0] is current[1]) is shared


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("carrier", [list, tuple, deque])
def test_same_keys_keep_stored_occurrences_without_a_write(
    mode: Literal["lazy", "eager"],
    carrier: Callable[[list[dict[str, Any]]], Any],
) -> None:
    """Compare and recover keys from the same view of the original items."""
    records = [{"id": 7, "name": "first"}, {"id": 7, "name": "second"}]
    parent = Parent(
        json={"id": 1, "name": "old", "many": carrier(records)},
        api=API(ROOT),
        write_mode=mode,
    )
    first, second = parent.many
    with requests_mock.Mocker() as http:
        http.patch(URL, status_code=204)
        parent.many = [7, 7]  # type: ignore[list-item]
        parent.save()
        assert http.call_count == 0
        assert parent.many[0] is first
        assert parent.many[1] is second

        parent.many = [7, 8]  # type: ignore[list-item]
        parent.save()
        assert http.call_count == 1
        assert http.last_request.json() == {"many": [7, 8]}


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("carrier", [set, frozenset])
def test_stored_unordered_carriers_compare_by_key(
    mode: Literal["lazy", "eager"],
    carrier: Callable[[list[int]], Any],
) -> None:
    """A stored set feeds an unordered field and compares without order."""
    parent = parent_from(mode=mode, members=carrier([7, 8]))
    members = {child.pk: child for child in parent.members}
    with requests_mock.Mocker() as http:
        parent.members = [8, 7]  # type: ignore[assignment]
        parent.save()
        assert http.call_count == 0
    assert all(members[child.pk] is child for child in parent.members)


@pytest.mark.parametrize("carrier", [tuple, deque])
def test_merge_replaces_a_collection_with_an_invalid_key(
    carrier: Callable[[list[dict[str, Any]]], Any],
) -> None:
    """An integer-key child cannot represent an updated float key."""
    parent = parent_from(many=carrier([{"id": 7}]))
    assert parent.many[0].pk == 7
    parent.update_from_json({"many": carrier([{"id": 7.0}])})
    with pytest.raises(FieldConversionError, match="many"):
        _ = parent.many


@pytest.mark.parametrize("carrier", [list, iter])
def test_nested_relation_after_an_unrelated_patch(
    carrier: Callable[[list[int]], Any],
) -> None:
    """Preserve a materialized child relation across a copy of its record."""

    @json_object
    class Outer(JSONObject):
        """The outer record copies its embedded parent after the write."""

        class_url = "outer/"
        id: int
        name: str
        nested: Parent

    outer = Outer(
        json={
            "id": 2,
            "name": "old",
            "nested": {"id": 1, "many": carrier([7, 8])},
        },
        api=API(API_ROOT),
    )
    if carrier is list:
        assert [child.pk for child in outer.nested.many] == [7, 8]

    with requests_mock.Mocker() as http:
        http.patch(f"{API_ROOT}outer/2/", status_code=204)
        http.put(PARENT_URL, status_code=204)
        outer.name = "new"
        outer.save()
        assert http.last_request.json() == {"name": "new"}
        if carrier is list:
            outer.nested.save(full=True)
            assert http.last_request.json() == {"id": 1, "many": [7, 8]}
        else:
            with pytest.raises(FieldConversionError, match=r"Parent.many:"):
                outer.nested.save(full=True)
            assert http.call_count == 1
            assert list(outer.nested.json["many"]) == [7, 8]


@pytest.mark.parametrize("source", ["patch"])
@pytest.mark.parametrize("use_subclass", [True])
@pytest.mark.parametrize("read_first", [False, True])
@pytest.mark.parametrize("change", ["remove"])
def test_set_retains_members_distinguished_by_prefetch(
    source: str, use_subclass: bool, read_first: bool, change: str
) -> None:
    """A prefetched subclass and an embedding can share a key in a set."""

    @json_object
    class BulkChild(Child):
        """A related model that can prefetch a subclass for a bare key."""

        @classmethod
        def bulk_get_by_pks(
            cls, pks: set[Any], *, api: Client, **kwargs: Any
        ) -> dict[Any, "BulkChild"]:
            return {
                key: (Subclass if use_subclass and key == 7 else cls)(
                    json={"id": key, "name": "bulk"}, api=api
                )
                for key in pks
            }

    @json_object
    class Subclass(BulkChild):
        """The prefetched result for key 7 in the mixed-class set."""

    @json_object
    class SetParent(Parent):
        """Use the bulk hook for the set relation."""

        members: set[BulkChild]  # type: ignore[assignment]

    embedded = {"id": 7, "name": "embedded"}
    updated = [7, 8, embedded] if change == "reorder" else [7, 8]
    with requests_mock.Mocker() as http:
        http.get(
            f"{ROOT}parents/",
            json=[{"id": 1, "name": "old", "members": [7, embedded, 8]}],
        )
        parent = next(SetParent.filter(api=API(ROOT), prefetch="members"))
        before = parent.members if read_first else None
        if before is not None:
            assert len(before) == (3 if use_subclass else 2)
        if source == "direct":
            parent.update_from_json({"members": updated})
        else:
            http.patch(URL, json={"members": updated})
            parent.name = "new"
            parent.save()
            assert http.last_request.json() == {"name": "new"}

        after = parent.members
        expected_members = {(BulkChild, 7), (BulkChild, 8)}
        if use_subclass and change == "reorder":
            expected_members.add((Subclass, 7))
        assert {
            (type(member), member.pk) for member in after
        } == expected_members
        if use_subclass and change == "remove":
            if before is not None:
                assert all(old is not new for old in before for new in after)
        else:
            if before is not None:
                assert after is before
            assert {member.name for member in after} == (
                {"bulk", "embedded"} if use_subclass else {"bulk"}
            )
        assert http.call_count == (1 if source == "direct" else 2)


def test_set_rechecks_reordering_with_custom_prefetched_equality() -> None:
    """Custom equality can make distinct keys represent one set member."""

    @json_object
    class BulkChild(Child):
        """Prefetch objects that compare equal across different keys."""

        @classmethod
        def bulk_get_by_pks(
            cls, pks: set[Any], *, api: Client, **kwargs: Any
        ) -> dict[Any, "BulkChild"]:
            return {key: EquivalentChild(id=key, api=api) for key in pks}

    @json_object
    class EquivalentChild(BulkChild):
        """All instances of this subclass compare equal."""

        def __eq__(self, other: object) -> bool:
            return type(self) is type(other)

        def __hash__(self) -> int:
            return hash(type(self))

    @json_object
    class SetParent(Parent):
        """Use the bulk hook for the set relation."""

        members: set[BulkChild]  # type: ignore[assignment]

    with requests_mock.Mocker() as http:
        http.get(f"{ROOT}parents/", json=[{"id": 1, "members": [7, 8]}])
        parent = next(SetParent.filter(api=API(ROOT), prefetch="members"))
        before = parent.members
        assert {(type(member), member.pk) for member in before} == {
            (EquivalentChild, 7),
        }

        parent.update_from_json({"members": [8, 7]})
        assert {(type(member), member.pk) for member in parent.members} == {
            (BulkChild, 7),
            (BulkChild, 8),
        }
        assert http.call_count == 1


def test_assignment_keeps_the_set_items_it_encodes() -> None:
    """A repeatable set input may yield different objects on each traversal."""

    class Varying(Collection[Child]):
        """Offer one child on the first pass and another on later passes."""

        def __init__(self) -> None:
            self.iterations = 0

        def __iter__(self) -> Iterator[Child]:
            self.iterations += 1
            return iter([first if self.iterations == 1 else second])

        def __len__(self) -> int:
            return 1

        def __contains__(self, item: object) -> bool:
            return item is first or item is second

    parent = parent_from(members=[])
    first, second = Child(id=7), Child(id=8)
    supplied = Varying()
    parent.members = supplied  # type: ignore[assignment]
    assert supplied.iterations == 1
    assert parent.json["members"] == [7]
    assert next(iter(parent.members)) is first


def test_eager_response_embedding_replaces_the_assigned_key() -> None:
    """A response can supply a new embedded record for the very key sent."""
    parent = parent_from(mode="eager", child={"id": 8, "name": "before"})
    assigned = Child(json={"id": 7, "name": "assigned"})
    with requests_mock.Mocker() as http:
        http.patch(PARENT_URL, json={"child": {"id": 7, "name": "server"}})
        parent.child = assigned
        assert http.last_request.json() == {"child": 7}
    assert parent.child is not assigned
    assert parent.child.name == "server"


def test_eager_comparison_failure_preserves_backing_state() -> None:
    """Plan eager cache installation before committing a response."""

    class BrokenRecord(dict[str, Any]):
        """Fail when relation comparison attempts to obtain the key."""

        def get(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("Cannot inspect this record")

    @json_object
    class BrokenResponse(Parent):
        """Install a caller-defined record only for the first write."""

        def merge_response(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            result = super().merge_response(*args, **kwargs)
            if result.get("broken"):
                result["child"] = BrokenRecord(id=7)
            return result

    parent = BrokenResponse(id=1, write_mode="eager", api=API(API_ROOT))
    parent.update_from_json({"child": 8, "raw": 42})
    assert parent.raw == 42
    assigned = Child(id=7)
    with requests_mock.Mocker() as http:
        http.patch(PARENT_URL, json={"broken": True, "raw": 3})
        with pytest.raises(RuntimeError, match="Cannot inspect"):
            parent.child = assigned
        assert parent.json == {"id": 1, "child": 8, "raw": 42}
        assert parent.raw == 42
        assert http.call_count == 1

        http.patch(PARENT_URL, status_code=204)
        parent.child = assigned
        assert parent.child is assigned
        assert http.call_count == 2


def test_graph_comparison_checks_aliases_into_a_common_subtree() -> None:
    """A common subtree can contain a back edge or share another root."""
    from eazyrest._models import _same_representation

    shared: list[Any] = []
    common = [shared]
    distinct: list[Any] = []
    assert not _same_representation(((common, common), (shared, distinct)))
    assert not _same_representation(((common, common), (distinct, shared)))

    left: list[Any] = []
    left.append(left)
    right: list[Any] = []
    right.append(right)
    assert _same_representation(((left, right),))
    ring: list[Any] = []
    ring.append([ring])
    assert not _same_representation(((left, ring),))

    for _ in range(1100):
        left = [left, left]
        right = [right, right]
    assert _same_representation(((left, right),))


def test_graph_comparison_preserves_raw_representation() -> None:
    """Compare what the decoder can observe, including a NaN payload."""
    from eazyrest._models import _same_representation

    nan = struct.unpack(">d", bytes.fromhex("7ff8000000000001"))[0]
    same_nan = struct.unpack(">d", bytes.fromhex("7ff8000000000001"))[0]
    other_nan = struct.unpack(">d", bytes.fromhex("7ff8000000000002"))[0]
    assert _same_representation(((nan, same_nan),))
    assert not _same_representation(((nan, other_nan),))
    assert not _same_representation(((1, True),))
    assert not _same_representation(((-0.0, 0.0),))
    assert not _same_representation((([0], (0,)),))
    assert not _same_representation(((deque([0], 1), deque([0], 2)),))
    assert not _same_representation((({"x": 1, "y": 2}, {"y": 2, "x": 1}),))
    assert not _same_representation((({0}, frozenset({0})),))


if __name__ == "__main__":
    save_cyclic_field(sys.argv[1])
