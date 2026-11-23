"""A hook works on copies of the object's JSON.

``merge_response()`` is given copies of the object's JSON and the update. An
override may change what it is given, as one that sorts a list that the server
keeps sorted does. The object's JSON and the field's cached value must still
agree after the write, and a hook that changes its arguments and then raises
leaves the object as it was.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import Any, Literal

import pytest
import requests_mock

from eazyrest import API, JSONObject, json_object
from eazyrest.eazyrest import _copy_json

BASE = "https://merge-copies.example/"
api = API(BASE)


@json_object
class Note(JSONObject):
    """A model whose server keeps the words sorted."""

    class_url = "/notes/"
    id: int
    title: str
    words: list[str]

    def merge_response(
        self,
        resp: Any,
        current: Any,
        sent: Any,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Sort the words of the current JSON in place."""
        merged = {**current, **sent}
        current["words"].sort()
        sent_words = sent.get("words")
        if sent_words is not None:
            sent_words.sort()
        merged["words"] = sorted(merged["words"])
        if merged["title"] == "boom":
            raise RuntimeError("the hook fails")
        return merged


Note.register_api(api)


def note(mode: Any = "lazy") -> Note:
    """Return a note whose words are not sorted yet."""
    return Note(
        json={"id": 1, "title": "t", "words": ["b", "a"]}, write_mode=mode
    )


def test_a_save_leaves_the_json_and_the_field_in_agreement() -> None:
    """A hook that sorts the current JSON in place does not change it."""
    obj = note()
    assert obj.words == ["b", "a"]
    obj.title = "x"
    with requests_mock.Mocker() as mocker:
        mocker.patch(BASE + "notes/1/", status_code=204)
        obj.save()
    assert obj.json["words"] == ["a", "b"]
    assert obj.words == ["a", "b"]


def test_an_eager_write_leaves_the_json_and_the_field_in_agreement() -> None:
    """The eager write gives the hook copies too."""
    obj = note("eager")
    assert obj.words == ["b", "a"]
    with requests_mock.Mocker() as mocker:
        mocker.patch(BASE + "notes/1/", status_code=204)
        obj.title = "x"
    assert obj.json["words"] == ["a", "b"]
    assert obj.words == ["a", "b"]


def test_a_hook_that_changes_its_arguments_and_raises_changes_nothing() -> (
    None
):
    """The object's JSON keeps its words as they were."""
    obj = note()
    obj.title = "boom"
    with requests_mock.Mocker() as mocker:
        mocker.patch(BASE + "notes/1/", status_code=204)
        with pytest.raises(RuntimeError):
            obj.save()
    assert obj.json["words"] == ["b", "a"]


@json_object
class Member(JSONObject):
    """A member that a team can embed in its JSON."""

    class_url = "/members/"
    id: int
    name: str


@json_object
class Team(JSONObject):
    """A team whose hook can edit its embedded member."""

    class_url = "/teams/"
    id: int
    name: str
    members: list[Member]

    def merge_response(
        self,
        resp: Any,
        current: Any,
        sent: Any,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Apply a server-supplied name to the first member."""
        if "Member-Name" in resp.headers:
            current["members"][0]["name"] = resp.headers["Member-Name"]
            if isinstance(current["members"], deque):
                current["members"].append(9)
        return super().merge_response(resp, current, sent)


Member.register_api(api)
Team.register_api(api)


@pytest.mark.parametrize("carrier", [list, tuple, deque])
def test_a_hook_can_edit_an_embedded_member(
    carrier: Callable[[list[Any]], Any],
) -> None:
    """An accepted edit updates the backing JSON and the decoded field."""
    obj = Team(
        json={
            "id": 1,
            "name": "old",
            "members": carrier([{"id": 7, "name": "before"}, 8]),
        }
    )
    original = obj.members[0]
    assert original.name == "before"
    obj.name = "new"
    with requests_mock.Mocker() as mocker:
        mocker.patch(
            BASE + "teams/1/",
            status_code=204,
            headers={"Member-Name": "after"},
        )
        obj.save()

    assert type(obj.json["members"]) is carrier
    assert original.name == "before"
    assert obj.json["members"][0]["name"] == "after"
    assert obj.members[0].name == "after"
    expected_keys = [7, 8, 9] if carrier is deque else [7, 8]
    assert [member.pk for member in obj.members] == expected_keys


@pytest.mark.parametrize("carrier", [tuple, deque])
@pytest.mark.parametrize("mode", ["lazy", "eager"])
def test_deep_relation_carrier_survives_accepted_patch_and_retry(
    carrier: Callable[[list[Any]], Any], mode: Literal["lazy", "eager"]
) -> None:
    """A deep child of an admitted carrier does not break response copying."""
    data: Any = 0
    for _ in range(700):
        data = [data]
    obj = Team(json={"id": 1, "name": "old", "members": []}, write_mode=mode)
    assert obj._json is not None
    obj._json["members"] = carrier([{"id": 7, "name": "member", "data": data}])
    with requests_mock.Mocker() as mocker:
        patch = mocker.patch(BASE + "teams/1/", status_code=204)
        if mode == "eager":
            obj.name = "new"
        else:
            obj.name = "new"
            obj.save()
        obj.save()

    assert (
        sum(request.method == "PATCH" for request in mocker.request_history)
        == 1
    )
    assert obj.name == "new"
    assert type(obj._json["members"]) is carrier
    assert patch.last_request.json() == {"name": "new"}


def test_carrier_copy_preserves_sharing_cycles_and_deque_limits() -> None:
    """A carrier copy retains supported graph relationships and its limit."""
    child: list[Any] = []
    cycle = (child,)
    child.append(cycle)
    copied_cycle = _copy_json(cycle, collection_root=True)
    assert copied_cycle[0][0] is copied_cycle

    shared: dict[str, Any] = {}
    copied = _copy_json((shared, shared), collection_root=True)
    assert copied[0] is copied[1]

    original = deque([shared], maxlen=3)
    copied_deque = _copy_json(original, collection_root=True)
    assert type(copied_deque) is deque
    assert copied_deque.maxlen == 3
    assert copied_deque[0] is not shared

    class Opaque:
        """An opaque set member with a reference to its container."""

        root: Any

    member = Opaque()
    native = frozenset({member})
    member.root = native
    copied_frozen = _copy_json(native, collection_root=True)
    assert type(next(iter(copied_frozen)).root) is frozenset
