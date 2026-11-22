"""A merge keeps the related objects whose keys the payload leaves as they are.

A load does, and so does a write's response. A change made in place to a
field's own collection, and a pending update of the field, still go.
"""

from __future__ import annotations

from typing import Any, Literal

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

api = API("https://merge-keys.example/")


@json_object
class Member(JSONObject):
    """A related model."""

    class_url = "/members/"
    id: int
    name: str


@json_object
class Team(JSONObject):
    """A model with a single relation, a list, and a set."""

    class_url = "/teams/"
    id: int
    lead: Member | None
    members: list[Member]
    guests: set[Member]


Member.register_api(api)
Team.register_api(api)

BODY: dict[str, Any] = {
    "id": 1,
    "lead": {"id": 7, "name": "a"},
    "members": [{"id": 7, "name": "a"}, {"id": 8, "name": "b"}],
    "guests": [{"id": 9, "name": "c"}],
}


@pytest.mark.parametrize("mode", ["lazy", "eager"])
def test_a_single_relation_assigned_its_key_keeps_the_loaded_child(
    mode: Literal["lazy", "eager"],
) -> None:
    """A child's own edit remains accessible after a no-op assignment."""
    obj = Team(json=BODY, write_mode=mode)
    lead = obj.lead
    assert lead is not None
    lead.set_write_mode("lazy")
    lead.name = "edited"

    with requests_mock.Mocker() as mocker:
        mocker.patch("https://merge-keys.example/members/7/", json={})
        obj.lead = 7  # type: ignore[assignment]
        assert obj.lead is lead
        assert obj.lead.name == "edited"
        assert mocker.call_count == 0
        obj.lead.save()

    assert mocker.call_count == 1
    assert mocker.last_request.json() == {"name": "edited"}
