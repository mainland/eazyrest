"""A constructor refuses every keyword before it sends a request.

Each keyword of the constructor is an assignment, and an assignment converts
its value before it loads the object. The constructor checks every name and
converts every value before its first assignment, so that a keyword that is
refused after others leaves no ``GET`` or ``PATCH`` behind it.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cached_property
from typing import Any, ClassVar

import pytest
import requests_mock

from eazyrest import API, JSONObject, UsageError, json_object

BASE = "https://constructor-keywords.example/"


class Base(JSONObject):
    """Models served by the mocked API."""


Base.register_api(API(BASE))


@json_object
class Todo(Base):
    """A model with a title and a flag."""

    class_url = "/todos/"
    id: int
    title: str
    done: bool


@json_object
class Region(Base):
    """A model with names that are no fields."""

    class_url = "/regions/"
    id: str
    label: str
    limit = 10

    @property
    def code(self) -> str:
        """Return a code that the program keeps."""
        return str(self.__dict__.get("_code"))

    @code.setter
    def code(self, value: str) -> None:
        self._code = value

    @cached_property
    def slow(self) -> str:
        """Return the key in capitals."""
        return self.id.upper()

    def remember(self, note: str) -> None:
        """Keep a public attribute of the program's own."""
        self.note = note


@pytest.mark.parametrize("reply", [{}, {"done": False}])
def test_a_field_that_json_lacks_is_missing_only_when_its_keyword_comes(
    reply: dict[str, Any],
) -> None:
    """Eager keywords write in turn, so a later one can fail after a write.

    The first write's response can supply the field that the later keyword
    needs.
    """
    with requests_mock.Mocker() as mocker:
        mocker.patch(BASE + "todos/1/", [{"json": reply}, {"json": {}}])
        if reply:
            Todo(
                json={"id": 1, "title": "old"},
                write_mode="eager",
                title="new",
                done=True,
            )
        else:
            with pytest.raises(AttributeError, match="'done' is missing"):
                Todo(
                    json={"id": 1, "title": "old"},
                    write_mode="eager",
                    title="new",
                    done=True,
                )
        sent = [r.json() for r in mocker.request_history]
    assert sent == (
        [{"title": "new"}, {"done": True}] if reply else [{"title": "new"}]
    )


def test_a_keyless_model_refuses_a_keyword_before_any_other_check() -> None:
    """The refusal of a keyword for a model without a key comes first."""

    @json_object
    class Entry(Base):
        """A model without a key."""

        name: str

    with pytest.raises(UsageError):
        Entry(name="a")


NAMES: dict[str, Callable[[Region], Any]] = {
    "a property with a setter": lambda r: setattr(r, "code", "N"),
    "a public attribute set in a method": lambda r: r.remember("x"),
    "a class attribute": lambda r: setattr(r, "limit", 5),
    "a misspelled field": lambda r: setattr(r, "lbael", "x"),
}


@pytest.mark.parametrize("assign", NAMES.values(), ids=NAMES)
def test_an_assignment_to_a_name_that_is_no_field_says_so(
    assign: Callable[[Region], Any],
) -> None:
    """The message says the name is no field and lists what may be assigned."""
    region = Region(json={"id": "north", "label": "N"})
    with pytest.raises(
        AttributeError, match=r"is no field of Region"
    ) as caught:
        assign(region)
    assert "begins with an underscore" in str(caught.value)


def test_the_names_that_may_be_assigned_are() -> None:
    """A field, pk, and a name that begins with an underscore."""
    region = Region(json={"id": "north", "label": "N"})
    region.label = "M"
    region.pk = "north"
    region._note = "x"  # type: ignore[attr-defined]
    assert region.__dict__["_note"] == "x"
    assert region.slow == "NORTH"


class _Audited(Base):
    """A base whose assignments are recorded."""

    seen: ClassVar[list[str]] = []

    def __setattr__(self, name: str, value: Any) -> None:
        if not name.startswith("_"):
            self.seen.append(name)
        super().__setattr__(name, value)


@json_object
class Audited(_Audited):
    """A model whose class defines ``__setattr__()``."""

    class_url = "/audited/"
    id: int
    name: str


def test_a_constructor_keyword_does_not_pass_through_setattr() -> None:
    """A model's ``__setattr__()`` sees an assignment and no keyword."""
    obj = Audited(json={"id": 1, "name": "a"}, write_mode="lazy")
    Audited.seen.clear()
    obj.name = "b"
    assert Audited.seen == ["name"]

    Audited.seen.clear()
    obj = Audited(json={"id": 1, "name": "a"}, name="b", write_mode="lazy")
    assert Audited.seen == []
    assert obj.name == "b"

    Audited.seen.clear()
    Audited(id=1, json={"id": 1, "name": "a"}, write_mode="lazy")
    assert Audited.seen == []
