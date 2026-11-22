"""A constructor refuses every keyword before it sends a request.

Each keyword of the constructor is an assignment, and an assignment converts
its value before it loads the object. The constructor checks every name and
converts every value before its first assignment, so that a keyword that is
refused after others leaves no ``GET`` or ``PATCH`` behind it.
"""

from typing import Any, Optional

import pytest
import requests_mock

from eazyrest import FieldConversionError, JSONObject, json_object

BASE = "https://constructor-keywords.example/"


BODY = {"id": 1, "title": "t", "done": False, "stamp": "s", "owner": 7}


REFUSED: dict[str, tuple[dict[str, Any], type[Exception], str]] = {
    "a name that is no field": (
        {"tilte": "typo"},
        AttributeError,
        "no field of Todo",
    ),
    "a read-only field": ({"stamp": "x"}, AttributeError, "read-only"),
    "a value that cannot convert": (
        {"owner": "7"},
        FieldConversionError,
        r"Todo\.owner",
    ),
    "a value that cannot convert in a write-only field": (
        {"secret": object()},
        FieldConversionError,
        r"Todo\.secret",
    ),
    "a second key": ({"pk": 2}, AttributeError, "cannot change"),
}


class Base(JSONObject):
    """Models served by the mocked API."""


@json_object
class User(Base):
    """A related model."""

    class_url = "/users/"
    id: int


@json_object(
    field_map={"reviewers": "reviewerIds"},
    read_only={"stamp"},
    write_only={"secret"},
)
class Todo(Base):
    """A model with every kind of field that a keyword may name."""

    class_url = "/todos/"
    id: int
    title: str
    done: bool
    stamp: str
    secret: str
    owner: Optional[User]  # noqa: UP045
    reviewers: list[User] | None


@pytest.mark.parametrize("position", ["first", "last"])
@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize(
    ("refused", "error", "named"), REFUSED.values(), ids=REFUSED
)
def test_a_keyword_that_is_refused_leaves_no_request_behind_any_other(
    refused: dict[str, Any],
    error: type[Exception],
    named: str,
    mode: str,
    position: str,
) -> None:
    """Nothing is sent, whichever keyword is refused and wherever it is."""
    good: dict[str, Any] = {"done": True, "title": "x"}
    keywords = (
        {**refused, "id": 1, **good}
        if position == "first"
        else {"id": 1, **good, **refused}
    )
    with requests_mock.Mocker() as mocker:
        mocker.get(BASE + "todos/1/", json=BODY)
        mocker.patch(BASE + "todos/1/", json={})
        with pytest.raises(error, match=named):
            Todo(write_mode=mode, **keywords)  # type: ignore[arg-type]
        assert mocker.call_count == 0
