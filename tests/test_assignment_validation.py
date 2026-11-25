"""An assignment validates its value before loading its stored field."""

from __future__ import annotations

import pytest
import requests_mock

from eazyrest import (
    API,
    FieldConversionError,
    JSONObject,
    json_object,
)


@json_object
class Note(JSONObject):
    """A resource whose detail response can omit a field."""

    class_url = "/notes/"
    id: int
    tags: list[str]


URL = "https://assignment.example/notes/1/"
Note.register_api(API("https://assignment.example/"))


@pytest.mark.parametrize("status", [200, 404])
def test_refused_value_leaves_a_lazy_object_unloaded(status: int) -> None:
    """An invalid value fails before its stored value is needed."""
    note = Note(id=1)
    with requests_mock.Mocker() as http:
        http.get(URL, status_code=status, json={"id": 1})
        with pytest.raises(FieldConversionError, match=r"Note\.tags"):
            note.tags = {"one", "two"}  # type: ignore[assignment]
        assert note._json is None
        assert note._pending_updates == {}
        assert http.call_count == 0
