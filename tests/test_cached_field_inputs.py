"""Cache retention follows the raw input supplied to each field."""

import struct
import subprocess
import sys
from collections import deque
from collections.abc import Callable
from typing import Any, Literal

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

ROOT = "https://cache.example/"
URL = ROOT + "parents/1/"


@json_object
class Child(JSONObject):
    """A related object."""

    class_url = "children/"
    id: int


@json_object
class Parent(JSONObject):
    """A parent with a field that exposes raw types and sharing."""

    class_url = "parents/"
    id: int
    name: str
    raw: Any
    child: Child
    many: list[Child]


def save_cyclic_field() -> None:
    """Save a scalar while the response hook returns an equivalent cycle."""

    class Cyclic(Parent):
        @classmethod
        def object_json(cls, payload: Any, **kwargs: Any) -> Any:
            items: list[Any] = []
            items.append(items)
            return {**payload, "raw": items}

    items: list[Any] = []
    items.append(items)
    parent = Cyclic(
        json={"id": 1, "name": "old", "raw": items},
        api=API(ROOT),
        write_mode="lazy",
    )
    with requests_mock.Mocker() as http:
        http.patch(URL, json={"id": 1, "name": "new"})
        parent.name = "new"
        parent.save()
        assert http.call_count == 1
        assert http.last_request.json() == {"name": "new"}
    stored = parent.json["raw"]
    assert stored[0] is stored


def test_scalar_patch_returns_with_an_unchanged_cycle() -> None:
    """Bound the traversal of a cycle after the mocked write succeeds."""
    subprocess.run([sys.executable, __file__], check=True, timeout=10)


@pytest.mark.parametrize("shared", [False, True])
def test_patch_replaces_changed_aliases_in_an_ordinary_field(
    shared: bool,
) -> None:
    """A response hook may split or join references within a field."""

    class Joined(Parent):
        @classmethod
        def object_json(cls, payload: Any, **kwargs: Any) -> Any:
            if shared:
                payload["raw"][1] = payload["raw"][0]
            return payload

    first: list[Any] = []
    second = [] if shared else first
    parent = Joined(
        json={"id": 1, "name": "old", "raw": [first, second]},
        api=API(ROOT),
        write_mode="lazy",
    )
    previous = parent.raw
    assert (previous[0] is previous[1]) is not shared
    with requests_mock.Mocker() as http:
        http.patch(URL, json={"id": 1, "name": "new", "raw": [[], []]})
        parent.name = "new"
        parent.save()
    current = parent.raw
    assert (current[0] is current[1]) is shared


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

    parent = BrokenResponse(id=1, write_mode="eager", api=API(ROOT))
    parent.update_from_json({"child": 8, "raw": 42})
    assert parent.raw == 42
    assigned = Child(id=7)
    with requests_mock.Mocker() as http:
        http.patch(URL, json={"broken": True, "raw": 3})
        with pytest.raises(RuntimeError, match="Cannot inspect"):
            parent.child = assigned
        assert parent.json == {"id": 1, "child": 8, "raw": 42}
        assert parent.raw == 42
        assert http.call_count == 1

        http.patch(URL, status_code=204)
        parent.child = assigned
        assert parent.child is assigned
        assert http.call_count == 2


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


if __name__ == "__main__":
    save_cyclic_field()
