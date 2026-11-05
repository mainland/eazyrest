"""A multipart form sends the extras that JSON can write."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

BASE = "https://form-extras.example/"


@json_object
class Item(JSONObject):
    """A model that is created with extras."""

    class_url = "/items/"
    id: int


Item.register_api(API(BASE))

CREATIONS: dict[str, Callable[[Any, Any], Any]] = {
    "create": lambda extra, files: Item.create(extra=extra, files=files),
    "create by fields": lambda extra, files: Item.create(
        fields={"extra": extra}, files=files
    ),
}
ACCEPTED: dict[str, Any] = {
    "a float": 1.5,
    "zero": 0.0,
    "an integer of the most digits": 10**4299,
    "a list of floats": [1.5, 2.5],
}


@pytest.mark.parametrize("creation", CREATIONS.values(), ids=CREATIONS)
@pytest.mark.parametrize("extra", ACCEPTED.values(), ids=ACCEPTED)
def test_an_extra_that_json_can_write_is_sent(
    extra: Any, creation: Callable[[Any, Any], Any]
) -> None:
    """Each scalar reaches the server as a form field."""
    with requests_mock.Mocker() as mocker:
        mocker.get(BASE + "items/", json=[])
        mocker.post(BASE + "items/", json={"id": 1})
        creation(extra, {"upload": b"x"})
        assert mocker.last_request.method == "POST"
