"""Encoding declared fields in a creation request."""

from __future__ import annotations

import datetime
import enum
from typing import Any

import pytest

from eazyrest import API, JSONObject, json_object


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
