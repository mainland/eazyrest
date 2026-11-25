"""Read deferred fields before loading or converting their stored values."""

import datetime
import sys
import types
from typing import Any

import pytest

from eazyrest import API, FieldConversionError, JSONObject, json_object


@pytest.mark.parametrize("loaded", [False, True])
@pytest.mark.parametrize(
    "hint", ["CalendarDay", "calendar.Day", "types_by_name['day']"]
)
def test_a_deferred_field_retries_before_loading(
    hint: str,
    loaded: bool,
    monkeypatch: pytest.MonkeyPatch,
    requests_mock: Any,
) -> None:
    """A failed lookup leaves the other fields and the later retry usable."""
    module = sys.modules[__name__]
    calendar = types.ModuleType("calendar_types")
    by_name: dict[str, type] = {}
    monkeypatch.setattr(module, "calendar", calendar, raising=False)
    monkeypatch.setattr(module, "types_by_name", by_name, raising=False)
    model: Any = json_object(
        type(
            "Record",
            (JSONObject,),
            {
                "__module__": __name__,
                "class_url": "/records/",
                "__annotations__": {"id": int, "title": str, "day": hint},
            },
        )
    )
    model.register_api(API("https://days.example/"))
    data = {"id": 1, "title": "a", "day": "2024-01-02"}
    requests_mock.get("https://days.example/records/1/", json=data)
    record = model(json=data) if loaded else model(id=1)
    if hint == "CalendarDay":
        with pytest.raises(NameError, match="CalendarDay"):
            _ = record.day
    else:
        with pytest.raises(
            FieldConversionError, match=r"^Record\.day:"
        ) as error:
            _ = record.day
        assert error.value.field == "day"
        assert error.value.model is model
        assert type(error.value.__cause__) is (
            AttributeError if hint == "calendar.Day" else KeyError
        )
    assert requests_mock.call_count == 0
    assert record.title == "a"
    monkeypatch.setattr(module, "CalendarDay", datetime.date, raising=False)
    monkeypatch.setattr(calendar, "Day", datetime.date, raising=False)
    by_name["day"] = datetime.date
    assert record.day == datetime.date(2024, 1, 2)
    assert requests_mock.call_count == (0 if loaded else 1)


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("missing_name", [False, True])
def test_a_refused_write_leaves_other_changes_pending(
    mode: str,
    missing_name: bool,
    monkeypatch: pytest.MonkeyPatch,
    requests_mock: Any,
) -> None:
    """Other edits survive a refusal and the field can be retried."""
    calendar = types.ModuleType("calendar_types")
    monkeypatch.setitem(globals(), "calendar", calendar)
    hint = "CalendarDay" if missing_name else "calendar.Day"
    model: Any = json_object(
        type(
            "Record",
            (JSONObject,),
            {
                "__module__": __name__,
                "class_url": "/records/",
                "__annotations__": {
                    "id": int,
                    "title": str,
                    "tags": list[str],
                    "day": hint,
                },
            },
        )
    )
    model.register_api(API("https://days.example/"))
    record = model(
        json={"id": 1, "title": "old", "tags": [], "day": "unknown"}
    )
    record.title = "new"
    record.tags.append("a")
    record.set_write_mode(mode)
    if missing_name:
        with pytest.raises(NameError, match="CalendarDay"):
            record.day = datetime.date(2024, 1, 3)
    else:
        with pytest.raises(FieldConversionError) as error:
            record.day = datetime.date(2024, 1, 3)
        assert error.value.model is model
        assert error.value.field == "day"
        assert type(error.value.__cause__) is AttributeError
    assert requests_mock.call_count == 0
    requests_mock.patch(
        "https://days.example/records/1/",
        json={
            "id": 1,
            "title": "confirmed",
            "tags": ["a"],
            "day": "2024-01-02",
        },
    )
    record.save()
    assert requests_mock.last_request.json() == {"title": "new", "tags": ["a"]}
    assert record.title == "confirmed"
    record.save()
    assert requests_mock.call_count == 1
    monkeypatch.setitem(globals(), "CalendarDay", datetime.date)
    monkeypatch.setattr(calendar, "Day", datetime.date, raising=False)
    assert record.day == datetime.date(2024, 1, 2)
    record.day = datetime.date(2024, 1, 3)
    record.save()
    assert requests_mock.call_count == 2
    assert requests_mock.last_request.json() == {"day": "2024-01-03"}
