"""An assignment validates its value before loading its stored field."""

from __future__ import annotations

from typing import Any

import pytest
import requests_mock

from eazyrest import (
    API,
    FieldConversionError,
    JSONObject,
    WriteMode,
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


@pytest.mark.parametrize("loaded", [False, True])
def test_missing_field_is_named_after_a_valid_assignment(loaded: bool) -> None:
    """A missing field names the attribute after the required load."""
    note = Note(json={"id": 1}) if loaded else Note(id=1)
    with requests_mock.Mocker() as http:
        http.get(URL, json={"id": 1})
        with pytest.raises(AttributeError, match=r"no attribute 'tags'"):
            note.tags = ["new"]
        assert http.call_count == int(not loaded)
        assert note._pending_updates == {}


@pytest.mark.parametrize("name", ["", "tagz", "class_url"])
def test_refused_public_name_identifies_the_model(name: str) -> None:
    """Only fields and private state may be assigned."""
    note = Note(id=1)
    with pytest.raises(AttributeError, match="is no field of Note"):
        setattr(note, name, "value")
    note._memo = "private"  # type: ignore[attr-defined]
    assert note.__dict__["_memo"] == "private"


@pytest.mark.parametrize("write_mode", ["lazy", "eager"])
@pytest.mark.parametrize(
    ("old", "new"),
    [
        (False, 0),
        (1, True),
        ({"nested": [False]}, {"nested": [0]}),
    ],
)
def test_assignments_distinguish_booleans_from_numbers(
    requests_mock: Any, write_mode: WriteMode, old: Any, new: Any
) -> None:
    """Assignments must distinguish JSON booleans from numbers.

    Args:
        write_mode: Write mode of the setting.
        old: Value the setting starts with.
        new: Assigned value, equal to ``old`` in Python but of a different JSON
            type.
    """

    @json_object
    class Setting(JSONObject):
        """Model with an arbitrary JSON value."""

        class_url = "/settings/"

        id: int
        value: Any

    patch = requests_mock.patch(
        "https://example.com/v1/settings/1/", status_code=204
    )
    Setting.register_api(API("https://example.com/v1/"))
    setting = Setting(json={"id": 1, "value": old}, write_mode=write_mode)

    setting.value = new
    setting.save()

    assert patch.call_count == 1
    # Inspect the serialized types as well as their values.
    assert type(patch.last_request.json()["value"]) is type(new)
    if isinstance(new, dict):
        assert type(patch.last_request.json()["value"]["nested"][0]) is int
    assert patch.last_request.json() == {"value": new}
    assert type(setting.value) is type(new)
