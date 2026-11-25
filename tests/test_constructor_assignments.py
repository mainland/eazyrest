"""A constructor checks every keyword and applies its encoding once.

A field that ``json=`` lacks is found missing only when its keyword is
assigned, after the writes of the keywords before it.
"""

from __future__ import annotations

from typing import Any, ClassVar

import pytest
import requests_mock

from eazyrest import (
    API,
    FieldConversionError,
    JSONObject,
    WriteMode,
    json_object,
)


class Tracked(JSONObject):
    """Record public attribute assignments made through the model."""

    assigned: ClassVar[list[str]] = []

    def __setattr__(self, name: str, value: Any) -> None:
        """Remember an assignment before delegating to its descriptor."""
        if not name.startswith("_"):
            self.assigned.append(name)
        super().__setattr__(name, value)


@json_object
class Note(Tracked):
    """A note with two writable fields."""

    class_url = "/notes/"
    id: int
    title: str
    tags: list[str]


URL = "https://keywords.example/notes/1/"
Note.register_api(API("https://keywords.example/"))


@pytest.mark.parametrize("mode", ["eager", "lazy"])
@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize(
    ("bad", "error"),
    [({"tags": {"a"}}, FieldConversionError), ({"typo": 1}, AttributeError)],
)
def test_constructor_refuses_bad_keywords_before_any_request(
    mode: WriteMode, first: bool, bad: dict[str, Any], error: type[Exception]
) -> None:
    """A refused keyword on either side of a valid field leaves no request."""
    good: dict[str, Any] = {"id": 1, "title": "new"}
    kwargs = {**bad, **good} if first else {**good, **bad}
    with requests_mock.Mocker() as http:
        http.get(URL, json={"id": 1, "title": "old", "tags": []})
        http.patch(URL, status_code=204)
        with pytest.raises(error):
            Note(write_mode=mode, **kwargs)
        assert http.call_count == 0


def test_eager_constructor_applies_keywords_in_order() -> None:
    """Two valid keywords load once and then write in keyword order."""
    with requests_mock.Mocker() as http:
        http.get(URL, json={"id": 1, "title": "old", "tags": []})
        http.patch(URL, status_code=204)
        Note(title="new", tags=["one"], id=1, write_mode="eager")
        assert [
            (r.method, r.json() if r.body else None)
            for r in http.request_history
        ] == [
            ("GET", None),
            ("PATCH", {"title": "new"}),
            ("PATCH", {"tags": ["one"]}),
        ]


def test_constructor_encodes_a_one_shot_value_once() -> None:
    """The assignment applies the encoding produced during validation."""
    with requests_mock.Mocker() as http:
        http.patch(URL, status_code=204)
        note = Note(json={"id": 1, "tags": []}, tags=iter(["one", "two"]))
        note.save()
        assert http.last_request.json() == {"tags": ["one", "two"]}


def test_model_setattr_sees_only_explicit_assignment() -> None:
    """A constructor keyword bypasses the model's attribute assignment hook."""
    Note.assigned.clear()
    note = Note(json={"id": 1, "title": "old"}, title="new", id=1)
    assert Note.assigned == []
    assert note.title == "new"
    note.title = "another"
    assert Note.assigned == ["title"]


@pytest.mark.parametrize("reply", [{}, {"tags": []}])
def test_a_field_that_json_lacks_is_missing_only_when_its_keyword_comes(
    reply: dict[str, Any],
) -> None:
    """Eager keywords write in turn, so a later one can fail after a write.

    The first write's response can supply the field that the later keyword
    needs.
    """
    with requests_mock.Mocker() as http:
        http.patch(URL, [{"json": reply}, {"json": {}}])
        if reply:
            Note(
                json={"id": 1, "title": "old"},
                write_mode="eager",
                title="new",
                tags=["one"],
            )
        else:
            with pytest.raises(AttributeError, match="tags"):
                Note(
                    json={"id": 1, "title": "old"},
                    write_mode="eager",
                    title="new",
                    tags=["one"],
                )
        sent = [r.json() for r in http.request_history]
    assert sent == (
        [{"title": "new"}, {"tags": ["one"]}] if reply else [{"title": "new"}]
    )
