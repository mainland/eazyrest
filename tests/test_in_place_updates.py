"""Writes include in-place edits once every changed field encodes."""

from __future__ import annotations

import datetime
from typing import Any

import pytest

from eazyrest import (
    API,
    FieldConversionError,
    JSONObject,
    WriteMode,
    json_object,
)


@json_object
class Timeline(JSONObject):
    """Model with a list of datetimes."""

    class_url = "/timelines/"

    id: int
    starts_at: list[datetime.datetime]


def test_eager_assignment_sends_value_pending_from_in_place_change(
    requests_mock: Any,
) -> None:
    """An eager assignment equal to an unsent in-place change is sent."""
    api = API("https://example.com/v3/")

    @json_object
    class Doc(JSONObject):
        """Model whose second field a partial object lacks."""

        class_url = "/docs/"

        id: int
        meta: dict[str, int]
        counts: dict[str, int]

    Doc.register_api(api)
    requests_mock.get(
        "https://example.com/v3/docs/1/",
        json={"id": 1, "meta": {}, "counts": {}},
    )
    patch = requests_mock.patch(
        "https://example.com/v3/docs/1/",
        json={"id": 1, "meta": {"": 0}, "counts": {}},
    )

    doc = Doc(id=1)
    doc.update_from_json({"id": 1, "meta": {}})
    doc.meta[""] = 0
    doc.set_write_mode("eager")
    # Reading a field the object lacks loads it and queues the change.
    assert doc.counts == {}
    assert not patch.called

    doc.meta = {"": 0}

    assert patch.call_count == 1
    assert patch.last_request.json() == {"meta": {"": 0}}


@json_object
class Profile(JSONObject):
    """Model with JSON values that are not converted."""

    class_url = "/profiles/"

    id: int
    settings: dict[str, Any]
    contacts: list[dict[str, Any]]


@pytest.mark.parametrize("write_mode", ["lazy", "eager"])
def test_value_changed_in_place_is_saved(
    requests_mock: Any, write_mode: WriteMode
) -> None:
    """A value read and then changed in place is sent by ``save()``.

    Args:
        write_mode: Write mode of the profile.
    """
    patch = requests_mock.patch(
        "https://example.com/v1/profiles/1/", status_code=204
    )
    payload = {"id": 1, "settings": {"theme": "light"}, "contacts": [{"n": 1}]}
    profile = Profile(json=payload, write_mode=write_mode)

    profile.settings["theme"] = "dark"
    profile.contacts[0]["n"] = 2

    # The change is a copy until save() detects it.
    assert profile.json["settings"] == {"theme": "light"}
    assert patch.call_count == 0
    profile.save()
    profile.save()

    assert patch.call_count == 1
    assert patch.last_request.json() == {
        "settings": {"theme": "dark"},
        "contacts": [{"n": 2}],
    }
    assert profile.json["settings"] == {"theme": "dark"}
    assert payload == {
        "id": 1,
        "settings": {"theme": "light"},
        "contacts": [{"n": 1}],
    }


def test_in_place_change_compares_encodings(requests_mock: Any) -> None:
    """Another spelling of an unchanged value is not a change."""
    patch = requests_mock.patch(
        "https://example.com/v1/timelines/1/", status_code=204
    )
    timeline = Timeline(json={"id": 1, "starts_at": ["2026-01-02T03:04:05Z"]})
    later = datetime.datetime(2026, 2, 1, tzinfo=datetime.UTC)

    assert len(timeline.starts_at) == 1
    timeline.save()
    assert patch.call_count == 0

    timeline.starts_at.append(later)
    timeline.save()

    assert patch.last_request.json() == {
        "starts_at": ["2026-01-02T03:04:05+00:00", later.isoformat()]
    }


def test_eager_assignment_sends_in_place_changes(
    requests_mock: Any,
) -> None:
    """An eager PATCH includes values changed in place."""
    patch = requests_mock.patch(
        "https://example.com/v1/profiles/1/", status_code=204
    )
    profile = Profile(
        json={"id": 1, "settings": {}, "contacts": []}, write_mode="eager"
    )

    profile.contacts.append({"n": 1})
    profile.settings = {"theme": "dark"}

    assert patch.last_request.json() == {
        "contacts": [{"n": 1}],
        "settings": {"theme": "dark"},
    }


def test_assignment_and_refresh_discard_in_place_changes(
    requests_mock: Any,
) -> None:
    """An assignment or a refresh wins over a change made in place."""
    requests_mock.get(
        "https://example.com/v1/profiles/1/",
        json={"id": 1, "settings": {}, "contacts": []},
    )
    patch = requests_mock.patch(
        "https://example.com/v1/profiles/1/", status_code=204
    )
    profile = Profile(json={"id": 1, "settings": {}, "contacts": []})

    profile.contacts.append({"n": 1})
    profile.contacts = []
    profile.settings["theme"] = "dark"
    profile.refresh()
    profile.save()

    assert patch.call_count == 0
    assert profile.contacts == []
    assert profile.settings == {}


def test_reload_keeps_in_place_changes(requests_mock: Any) -> None:
    """Loading the rest of a partial object keeps changes made in place."""
    requests_mock.get(
        "https://example.com/v1/profiles/1/",
        json={"id": 1, "settings": {}, "contacts": []},
    )
    patch = requests_mock.patch(
        "https://example.com/v1/profiles/1/", status_code=204
    )
    profile = Profile(id=1)
    profile.update_from_json({"contacts": []})

    profile.contacts.append({"n": 1})
    assert profile.settings == {}
    profile.save()

    assert profile.contacts == [{"n": 1}]
    assert patch.last_request.json() == {"contacts": [{"n": 1}]}


@json_object
class Diary(JSONObject):
    """Resource with two collection fields that can be changed in place."""

    class_url = "/diaries/"

    id: int
    tags: list[str]
    days: list[datetime.date]


@pytest.mark.parametrize("bad_first", [True, False])
def test_failed_in_place_encoding_queues_nothing(
    requests_mock: Any, bad_first: bool
) -> None:
    """A save that cannot encode one change queues none of them.

    Args:
        bad_first: Whether the unencodable field is read and edited first.
    """
    patch = requests_mock.patch(
        "https://mocked.example/diaries/1/", status_code=204
    )
    diary = Diary(json={"id": 1, "tags": ["a"], "days": ["2024-01-01"]})
    if bad_first:
        days, tags = diary.days, diary.tags
    else:
        tags, days = diary.tags, diary.days

    def bad() -> None:
        """Append a datetime, which a date field cannot write."""
        days.append(datetime.datetime(2024, 1, 2, 3))  # noqa: DTZ001

    if bad_first:
        bad()
    tags.append("b")
    if not bad_first:
        bad()

    with pytest.raises(FieldConversionError, match=r"Diary\.days"):
        diary.save()

    assert diary._pending_updates == {}
    assert not patch.called

    days.pop()
    diary.save()

    assert patch.last_request.json() == {"tags": ["a", "b"]}
    assert diary._pending_updates == {}


def test_a_second_edit_to_the_same_container_is_saved(
    requests_mock: Any,
) -> None:
    """A caller can keep editing the container after saving it."""
    patch = requests_mock.patch(
        "https://example.com/v1/profiles/1/", status_code=204
    )
    profile = Profile(json={"id": 1, "settings": {}, "contacts": []})
    settings = profile.settings
    settings["x"] = 1
    profile.save()
    settings["y"] = 2
    profile.save()
    assert [request.json() for request in patch.request_history] == [
        {"settings": {"x": 1}},
        {"settings": {"x": 1, "y": 2}},
    ]


Profile.register_api(API("https://example.com/v1/"))
Timeline.register_api(API("https://example.com/v1/"))
Diary.register_api(API("https://mocked.example/"))
