"""Cache retention follows the raw input supplied to each field."""

import struct
import subprocess
import sys
from collections import deque
from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

ROOT = "https://cache.example/"
URL = ROOT + "parents/1/"


@json_object
class Parent(JSONObject):
    """A parent with a field that exposes raw types and sharing."""

    class_url = "parents/"
    id: int
    name: str
    raw: Any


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
    previous = parent.raw
    with requests_mock.Mocker() as http:
        http.patch(URL, json={"id": 1, "name": "new"})
        parent.name = "new"
        parent.save()
        assert http.call_count == 1
        assert http.last_request.json() == {"name": "new"}
    assert parent.raw is previous
    assert parent.raw[0] is previous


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


def test_patch_recomputes_a_reader_that_uses_another_field() -> None:
    """A custom decoder can read a price and rate from the same object."""

    @json_object
    class Bill(JSONObject):
        class_url = "bills/"
        id: int
        price: float
        rate: int

        def from_json(self, value: Any, ty: type[Any]) -> Any:
            if ty is float:
                return value * self.json["rate"]
            return super().from_json(value, ty)

    bill = Bill(
        json={"id": 1, "price": 2.0, "rate": 10},
        api=API(ROOT),
        write_mode="lazy",
    )
    assert bill.price == 20.0
    with requests_mock.Mocker() as http:
        http.patch(ROOT + "bills/1/", json={"id": 1, "price": 2.0, "rate": 20})
        bill.rate = 20
        bill.save()
        assert http.last_request.json() == {"rate": 20}
    assert bill.price == 40.0


def test_graph_comparison_checks_aliases_into_a_common_subtree() -> None:
    """A common subtree can contain a back edge or share another root."""
    from eazyrest.eazyrest import _same_representation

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
    from eazyrest.eazyrest import _same_representation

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
    save_cyclic_field()
