"""A keyword of the constructor writes what an assignment of it writes.

Each keyword is an assignment, so the constructor converts its value once and
applies what the conversion gave. A one-shot iterable, which the conversion
uses up, is written as its items.
"""

from __future__ import annotations

from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

BASE = "https://constructor-parity.example/"

CALLS: list[Any] = []


class Base(JSONObject):
    """Models served by the mocked API."""


Base.register_api(API(BASE))


@json_object
class Tag(Base):
    """A related model."""

    class_url = "/tags/"
    id: int


@json_object
class Post(Base):
    """A model with a field of each kind that a keyword may write."""

    class_url = "/posts/"
    id: int
    labels: list[str]
    marks: set[int]
    tags: list[Tag]
    owner: Tag | None
    note: str


BODY = {
    "id": 1,
    "labels": ["x"],
    "marks": [],
    "tags": [9],
    "owner": None,
    "note": "",
}


def _write(
    how: str, mode: str, values: dict[str, Any]
) -> tuple[list[tuple[str, str, Any]], dict[str, Any], int]:
    """Write the values by the constructor or by assignments.

    Returns:
        The requests sent, the object's JSON and the values that it reads for
        the fields written, and how many times a conversion's ``encode()`` ran.
    """
    CALLS.clear()
    with requests_mock.Mocker() as mocker:
        mocker.get(BASE + "posts/1/", json=BODY)
        mocker.patch(BASE + "posts/1/", json={})
        if how == "constructor":
            post = Post(id=1, write_mode=mode, **values)  # type: ignore[arg-type]
        else:
            post = Post(id=1, write_mode=mode)  # type: ignore[arg-type]
            for name, value in values.items():
                setattr(post, name, value)
        if mode == "lazy":
            post.save()
        sent = [
            (r.method, r.path, r.json() if r.body else None)
            for r in mocker.request_history
        ]
        read = {"json": post.json} | {
            name: getattr(post, name) for name in values if name != "secrets"
        }
    return sent, read, len(CALLS)


@pytest.mark.parametrize("mode", ["lazy", "eager"])
def test_a_one_shot_iterable_keyword_is_written_as_its_items(
    mode: str,
) -> None:
    """The items are sent, where an empty list once was."""
    sent, _, _ = _write(
        "constructor", mode, {"labels": (s for s in ["a", "b"])}
    )
    assert sent[-1] == ("PATCH", "/posts/1/", {"labels": ["a", "b"]})
