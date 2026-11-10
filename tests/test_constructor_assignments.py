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
