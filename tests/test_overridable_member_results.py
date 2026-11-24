"""A member that a subclass may override is read through one checked call.

A result of the wrong type raises an error that names the class and the member,
before the library's own code fails on it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object

BASE = "https://member-results.example/"
api = API(BASE)

RESULT: Any = None
"""What the overridden members of the models below give."""


def _result(*args: Any, **kwargs: Any) -> Any:
    """Return the result that the current test chose."""
    return RESULT


@json_object
class ByItems(JSONObject):
    """A model whose collection hook gives the chosen result."""

    class_url = "/by-items/"
    id: int

    collection_items = classmethod(_result)


@json_object
class ByResponse(JSONObject):
    """A model whose response hook gives the chosen result."""

    class_url = "/by-response/"
    id: int

    collection_items_from_response = classmethod(_result)


for model in (ByItems, ByResponse):
    model.register_api(api)


@pytest.fixture(autouse=True)
def served() -> Iterator[requests_mock.Mocker]:
    """Serve every resource, and reset the chosen result afterwards."""
    global RESULT
    with requests_mock.Mocker() as mocker:
        mocker.register_uri(requests_mock.ANY, requests_mock.ANY, json={})
        mocker.get(BASE + "by-items/", json=[{"id": 1}])
        mocker.get(BASE + "by-response/", json=[{"id": 1}])
        mocker.get(BASE + "wrapped/1/", json={"id": 1, "name": "a"})
        mocker.patch(BASE + "merged/1/", json={"id": 1, "name": "b"})
        yield mocker
    RESULT = None


def choose(result: Any) -> None:
    """Choose what the overridden members give."""
    global RESULT
    RESULT = result


# Each calls a hook through an entry point that reads it, and gives the class
# and the member that the error names, and the error's class.
HOOKS: dict[str, tuple[Callable[[], Any], str, type[Exception]]] = {
    "collection_items": (
        lambda: list(ByItems.filter()),
        r"ByItems\.collection_items\(\)",
        TypeError,
    ),
    "collection_items_from_response": (
        lambda: list(ByResponse.filter()),
        r"ByResponse\.collection_items_from_response\(\)",
        TypeError,
    ),
}


@pytest.mark.parametrize("wrong", [None, 3])
@pytest.mark.parametrize(
    ("call", "named", "error"), HOOKS.values(), ids=HOOKS.keys()
)
def test_a_hook_that_gives_the_wrong_type_is_named(
    call: Callable[[], Any], named: str, error: type[Exception], wrong: Any
) -> None:
    """The error names the class and the hook and is no ``AttributeError``."""
    choose(wrong)
    with pytest.raises(error, match=named) as caught:
        call()
    assert not isinstance(caught.value, AttributeError)
