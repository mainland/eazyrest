"""Encoding declared fields in a creation request."""

from __future__ import annotations

import datetime
import enum
from typing import TYPE_CHECKING, Any

import pytest

from eazyrest import API, JSONObject, json_object

if TYPE_CHECKING:
    from datetime import date as LaterDay


class Phase(str, enum.Enum):  # noqa: UP042
    """A wire value that an enum member names."""

    READY = "ready"


@json_object(field_map={"starts": "times"})
class Run(JSONObject):
    """A record with remapped and nested typed fields."""

    class_url = "/runs/"
    id: int
    starts: list[datetime.datetime]
    phases: list[Phase]


def test_creation_encodes_fields_and_preserves_extra_keys(
    requests_mock: Any,
) -> None:
    """Python field names and values become JSON, and extras pass through."""
    api = API("https://example.test/")
    send = requests_mock.post("https://example.test/runs/", json={"id": 1})
    start = datetime.datetime(2024, 4, 1, tzinfo=datetime.UTC)
    run = Run.create(
        api=api,
        starts=[start],
        fields={"phases": (Phase.READY,), "extra": [1]},
    )
    assert send.last_request.json() == {
        "times": [start.isoformat()],
        "phases": ["ready"],
        "extra": [1],
    }
    assert run.starts == [start]
    assert run.phases == [Phase.READY]
    assert "extra" not in run.json


def test_two_names_cannot_overwrite_one_creation_field(
    requests_mock: Any,
) -> None:
    """Field renaming refuses a collision before sending the POST."""
    with pytest.raises(
        TypeError, match="Multiple fields use the JSON key times"
    ):
        Run.create(
            api=API("https://example.test/"), starts=[], fields={"times": []}
        )
    assert not requests_mock.called


def test_creation_resolves_only_fields_it_sends(
    requests_mock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deferred type can be omitted, refused, then retried."""

    @json_object
    class Record(JSONObject):
        class_url = "/records/"
        id: int
        value: LaterDay

    api = API("https://example.test/")
    post = requests_mock.post("https://example.test/records/", json={"id": 1})
    assert Record.create(api=api).id == 1
    with pytest.raises(NameError, match="LaterDay"):
        Record.create(api=api, value=datetime.date(2024, 4, 1))
    assert post.call_count == 1
    monkeypatch.setitem(globals(), "LaterDay", datetime.date)
    Record.create(api=api, value=datetime.date(2024, 4, 1))
    assert post.last_request.json() == {"value": "2024-04-01"}
