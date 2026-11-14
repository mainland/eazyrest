"""Cache retention follows raw field inputs and relation reads."""

import math
import struct
import subprocess
import sys
from collections import deque
from collections.abc import Callable, Collection, Iterable, Iterator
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


@pytest.mark.parametrize("source", ["direct", "patch", "put", "load"])
def test_ordinary_field_reads_the_new_raw_type(source: str) -> None:
    """Install an equal-valued response with an observably different type."""
    if source == "load":
        parent = Parent(id=1, api=API(API_ROOT))
        parent.update_from_json({"raw": 7})
    else:
        parent = parent_from(raw=7)
    assert type(parent.raw) is int

    with requests_mock.Mocker() as http:
        if source == "direct":
            parent.update_from_json({"raw": 7.0})
            assert http.call_count == 0
        elif source == "load":
            http.get(PARENT_URL, json={"name": "new", "raw": 7.0})
            assert parent.name == "new"
            assert http.call_count == 1
        else:
            http.register_uri(source.upper(), PARENT_URL, json={"raw": 7.0})
            parent.name = "new"
            parent.save(full=source == "put")
            assert http.call_count == 1
    assert type(parent.json["raw"]) is float
    assert type(parent.raw) is float


@pytest.mark.parametrize("source", ["direct", "patch"])
def test_changed_embedded_values_are_decoded_again(source: str) -> None:
    """A cached child exposes the new numeric types and signed zero."""
    parent = parent_from(child={"id": 7, "raw": [7, -0.0], "decoded": 7})
    child = parent.child
    assert child.decoded.name == "int"
    update = {"child": {"id": 7, "raw": [7.0, 0.0], "decoded": 7.0}}
    with requests_mock.Mocker() as http:
        if source == "direct":
            parent.update_from_json(update)
        else:
            http.patch(PARENT_URL, json=update)
            parent.name = "new"
            parent.save()
    assert parent.child is not child
    assert type(parent.child.raw[0]) is float
    assert math.copysign(1, parent.child.raw[1]) == 1
    assert parent.child.decoded.name == "float"


@pytest.mark.parametrize("source", ["direct", "patch"])
def test_unchanged_embedded_input_keeps_the_childs_own_update(
    source: str,
) -> None:
    """An unchanged embedding leaves an unsaved child edit reachable."""
    record = {"id": 7, "name": "old", "raw": -0.0}
    parent = parent_from(child=record)
    child = parent.child
    child.name = "new child"
    with requests_mock.Mocker() as http:
        if source == "direct":
            parent.update_from_json({"child": record})
        else:
            http.patch(PARENT_URL, json={"child": record})
            parent.name = "new parent"
            parent.save()
        assert parent.child is child
        http.patch(CHILD_URL, status_code=204)
        parent.child.save()
        assert http.last_request.json() == {"name": "new child"}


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
    parent = parent_from(mode=mode, many=carrier(records))
    first, second = parent.many
    with requests_mock.Mocker() as http:
        http.patch(PARENT_URL, status_code=204)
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


@pytest.mark.parametrize("carrier", [set, frozenset])
def test_merge_replaces_a_sequence_with_an_unsupported_carrier(
    carrier: Callable[[list[int]], Any],
) -> None:
    """An authoritative update cannot retain a read of the previous array."""
    parent = parent_from(many=[7])
    assert parent.many[0].pk == 7
    parent.update_from_json({"many": carrier([7])})
    with pytest.raises(FieldConversionError, match=r"Parent\.many: .*got"):
        _ = parent.many


@pytest.mark.parametrize("operation", ["read", "assign", "put"])
def test_stored_relation_refuses_an_iterable_before_advancing(
    operation: str,
) -> None:
    """Do not advance a producer to inspect its stored relation values."""

    class Producer:
        """An input that must be refused before it can produce an item."""

        def __iter__(self) -> Iterator[int]:
            pytest.fail("A stored relation advanced its producer")

    parent = parent_from(many=Producer())

    def use_relation() -> None:
        if operation == "read":
            _ = parent.many
        elif operation == "assign":
            parent.many = [Child(id=7)]
        else:
            parent.save(full=True)

    with requests_mock.Mocker() as http:
        parent.name = "pending"
        with pytest.raises(
            FieldConversionError, match=r"Parent.many: .*Producer"
        ):
            use_relation()
        assert parent.name == "pending"
        assert http.call_count == 0


@pytest.mark.parametrize("prefetch", [None, "many"])
@pytest.mark.parametrize("carrier", [list, iter, set, frozenset])
def test_collection_hook_keeps_replayable_relation_values(
    prefetch: str | None, carrier: Callable[[Iterable[int]], Any]
) -> None:
    """Prefetch and the parent read the same replayable field values."""
    source = iter([7, 8])
    stored = carrier(source)
    bulk_calls: list[set[int | str]] = []

    @json_object
    class BulkChild(Child):
        """A related model whose hook records the requested keys."""

        @classmethod
        def bulk_get_by_pks(
            cls, pks: Iterable[int | str], *, api: Client, **kwargs: Any
        ) -> dict[int | str, "BulkChild"]:
            bulk_calls.append(set(pks))
            return {key: cls(id=key, api=api) for key in bulk_calls[-1]}

    @json_object
    class HookParent(Parent):
        """A parent whose collection hook supplies the relation values."""

        many: list[BulkChild]  # type: ignore[assignment]

        @classmethod
        def collection_items(
            cls, payload: Any, *, api: Client, **kwargs: Any
        ) -> Iterable[Any]:
            yield {"id": 1, "many": stored}

    with requests_mock.Mocker() as http:
        http.get(f"{API_ROOT}parents/", json=[])
        http.put(PARENT_URL, status_code=204)
        results = HookParent.filter(api=API(API_ROOT), prefetch=prefetch)
        if carrier is list:
            parent = next(results)
            assert [child.pk for child in parent.many] == [7, 8]
            assert bulk_calls == ([{7, 8}] if prefetch else [])
            parent.save(full=True)
            assert http.last_request.json() == {"id": 1, "many": [7, 8]}
        else:
            with pytest.raises(
                FieldConversionError,
                match=rf"HookParent.many: .*got {type(stored).__name__}",
            ):
                _ = next(results).many
            assert bulk_calls == []
            if carrier is iter:
                assert next(source) == 7
            assert http.call_count == 1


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


def test_set_uses_the_first_embedded_occurrence_for_a_key() -> None:
    """Reordering duplicate embedded records can change the set's value."""
    records = [{"id": 7, "name": "first"}, {"id": 7, "name": "second"}]
    parent = parent_from(members=records)
    before = next(iter(parent.members))
    assert before.name == "first"

    parent.update_from_json({"members": [*records, 8]})
    existing = next(child for child in parent.members if child.pk == 7)
    parent.update_from_json({"members": [8, *records]})
    assert next(child for child in parent.members if child.pk == 7) is existing
    parent.update_from_json({"members": [8, *reversed(records)]})
    assert (
        next(child for child in parent.members if child.pk == 7).name
        == "second"
    )


@pytest.mark.parametrize("source", ["direct", "patch"])
@pytest.mark.parametrize("use_subclass", [False, True])
@pytest.mark.parametrize("read_first", [False, True])
@pytest.mark.parametrize("change", ["reorder", "remove"])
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
            f"{API_ROOT}parents/",
            json=[{"id": 1, "name": "old", "members": [7, embedded, 8]}],
        )
        parent = next(SetParent.filter(api=API(API_ROOT), prefetch="members"))
        before = parent.members if read_first else None
        if before is not None:
            assert len(before) == (3 if use_subclass else 2)
        if source == "direct":
            parent.update_from_json({"members": updated})
        else:
            http.patch(PARENT_URL, json={"members": updated})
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
        http.get(f"{API_ROOT}parents/", json=[{"id": 1, "members": [7, 8]}])
        parent = next(SetParent.filter(api=API(API_ROOT), prefetch="members"))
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


def test_opaque_leaf_retention_uses_identity_without_calling_equality() -> (
    None
):
    """A distinct opaque value invalidates a child regardless of equality."""

    class Token:
        """Keep identity across ownership copies and refuse comparison."""

        def __deepcopy__(self, memo: dict[int, Any]) -> "Token":
            return self

        def __eq__(self, other: object) -> bool:
            raise AssertionError("Cache comparison called opaque equality")

    first = Token()
    parent = parent_from(child={"id": 7, "raw": first})
    child = parent.child
    parent.update_from_json({"child": {"id": 7, "raw": first}})
    assert parent.child is child

    second = Token()
    parent.update_from_json({"child": {"id": 7, "raw": second}})
    assert parent.child is not child
    assert parent.child.json["raw"] is second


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
