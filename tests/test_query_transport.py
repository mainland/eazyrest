"""Transport options apply to a model query and its creation on a miss."""

from __future__ import annotations

from typing import Any

from eazyrest import API, JSONObject, json_object
from eazyrest._models import _Client

BASE = "https://example.com/v1/"


@json_object
class Note(JSONObject):
    """Model whose requests the tests send."""

    class_url = "/notes/"

    id: int
    text: str


Note.register_api(API(BASE))


def test_checked_request_options_reach_requests_made_by_the_collection_hook(
    requests_mock: Any,
) -> None:
    """A collection hook can send another request through the selected API."""

    class Rows(Note):
        @classmethod
        def collection_items(
            cls, payload: Any, *, api: _Client, **kwargs: Any
        ) -> Any:
            return api.get(payload["next"]).json()

    requests_mock.get(BASE + "notes/", json={"next": "more/"})
    requests_mock.get(BASE + "more/", json=[{"id": 3}])
    obj = Rows.get(request_options={"timeout": 2})
    assert obj.id == 3
    assert [req.timeout for req in requests_mock.request_history] == [2, 2]
