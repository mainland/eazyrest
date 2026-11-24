"""A member that a subclass may override is read through one checked call.

A result of the wrong type raises an error that names the class and the member,
before the library's own code fails on it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, ResponseShapeError, json_object

BASE = "https://member-results.example/"
api = API(BASE)

RESULT: Any = None
"""What the overridden members of the models below give."""


def _result(*args: Any, **kwargs: Any) -> Any:
    """Return the result that the current test chose."""
    return RESULT


@json_object
class Member(JSONObject):
    """A related model whose bulk lookup gives the chosen result."""

    class_url = "/members/"
    id: int

    bulk_get_by_pks = classmethod(_result)


@json_object
class Team(JSONObject):
    """A model with a prefetched relation."""

    class_url = "/teams/"
    id: int
    lead: Member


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


@json_object
class Merged(JSONObject):
    """A model whose write hook gives the chosen result."""

    class_url = "/merged/"
    id: int
    name: str

    merge_response = _result


@json_object
class Wrapped(JSONObject):
    """A model whose single-object hook gives the chosen result."""

    class_url = "/wrapped/"
    id: int
    name: str

    object_json = classmethod(_result)


@json_object
class Plain(JSONObject):
    """A model that overrides no hook."""

    class_url = "/plain/"
    id: int
    name: str


for model in (Member, Team, ByItems, ByResponse, Merged, Wrapped):
    model.register_api(api)
Plain.register_api(api)


@pytest.fixture(autouse=True)
def served() -> Iterator[requests_mock.Mocker]:
    """Serve every resource, and reset the chosen result afterwards."""
    global RESULT
    with requests_mock.Mocker() as mocker:
        mocker.register_uri(requests_mock.ANY, requests_mock.ANY, json={})
        mocker.get(BASE + "teams/", json=[{"id": 1, "lead": 7}])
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


def lazy_save() -> None:
    """Change a field of a ``Merged`` object and save it."""
    obj = Merged(json={"id": 1, "name": "a"})
    obj.name = "b"
    obj.save()


# Each calls a hook through an entry point that reads it, and gives the class
# and the member that the error names, and the error's class.
HOOKS: dict[str, tuple[Callable[[], Any], str, type[Exception]]] = {
    "bulk_get_by_pks": (
        lambda: list(Team.filter(prefetch="lead")),
        r"Member\.bulk_get_by_pks\(\)",
        TypeError,
    ),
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
    "merge_response": (
        lazy_save,
        r"Merged\.merge_response\(\)",
        ResponseShapeError,
    ),
    "object_json": (
        lambda: Wrapped(id=1).name,
        r"Wrapped\.object_json\(\)",
        ResponseShapeError,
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


@pytest.mark.parametrize("body", [7, "text", None, True])
@pytest.mark.parametrize(
    ("use", "phrase"),
    [
        (lambda: Plain(id=1).name, "Plain response is not a JSON object"),
        (
            lambda: Plain.create(name="a"),
            "Plain response is not a JSON object",
        ),
    ],
    ids=["load", "create"],
)
def test_a_scalar_response_blames_the_response_when_no_hook_is_overridden(
    use: Callable[[], Any],
    phrase: str,
    body: Any,
    served: requests_mock.Mocker,
) -> None:
    """The message blames the response, not a hook that is not written."""
    served.register_uri(
        requests_mock.ANY,
        requests_mock.ANY,
        text=json.dumps(body),
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(ResponseShapeError) as caught:
        use()
    message = str(caught.value)
    assert "object_json" not in message
    assert phrase in message
    assert caught.value.response is not None


def create_one() -> None:
    """Create an object, whose response ``merge_response()`` reads."""
    Merged.create(name="a")


# A member that two entry points read gives one error at both.
SHARED_MEMBERS: dict[str, tuple[Callable[[], Any], Callable[[], Any]]] = {
    "merge_response": (lazy_save, create_one),
}


@pytest.mark.parametrize("member", SHARED_MEMBERS)
def test_every_entry_point_that_reads_a_member_says_the_same_words(
    member: str,
) -> None:
    """The class, the member, the type, and the error class agree."""
    choose([1, 2])
    messages = []
    classes = []
    for call in SHARED_MEMBERS[member]:
        with pytest.raises((TypeError, ResponseShapeError)) as caught:
            call()
        messages.append(str(caught.value).split(" (")[0])
        classes.append(type(caught.value))
    assert messages[0] == messages[1]
    assert classes[0] is classes[1]
    assert f".{member}() must return " in messages[0]
    assert messages[0].endswith(", got list")
