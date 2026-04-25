"""A sequence field keeps the order of the list or tuple given to it."""

from __future__ import annotations

from collections import deque

from eazyrest import (
    API,
    JSONObject,
    json_object,
)

BASE = "https://set-plain-sequences.example/"


class Base(JSONObject):
    """Models served by the mocked API."""


Base.register_api(API(BASE))


@json_object
class Labeled(Base):
    """A model with ordered sequences of plain values."""

    class_url = "/labeled/"
    id: int
    labels: list[str]
    codes: tuple[int, ...]
    queue: deque[str]
    grid: list[list[str]]


def loaded(mode: str = "lazy") -> Labeled:
    """Return an object that has read its fields."""
    return Labeled(
        json={
            "id": 1,
            "labels": ["x"],
            "codes": [1],
            "queue": ["x"],
            "grid": [["x"]],
        },
        write_mode=mode,  # type: ignore[arg-type]
    )


def test_a_list_and_a_tuple_for_a_sequence_keep_their_order() -> None:
    """Only a set has no order to keep."""
    obj = loaded()
    for value in (["b", "a"], ("b", "a")):
        obj.labels = value  # type: ignore[assignment]
        assert obj.json["labels"] == ["b", "a"]
        obj.queue = value  # type: ignore[assignment]
        assert obj.json["queue"] == ["b", "a"]
    obj.codes = (3, 1, 2)
    assert obj.json["codes"] == [3, 1, 2]
    obj.grid = [["b", "a"], ["c"]]
    assert obj.json["grid"] == [["b", "a"], ["c"]]
