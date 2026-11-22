"""A hook works on copies of the object's JSON, and its result is copied.

``merge_response()`` is given copies of the object's JSON and the update. An
override may change what it is given, as one that sorts a list that the server
keeps sorted does. The object's JSON and the field's cached value must still
agree after the write, and a hook that changes its arguments and then raises
leaves the object as it was. The object copies what an override of
``merge_response()`` or ``object_json()`` returns, so the hook may reuse it.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import Any, Literal

import pytest
import requests_mock

from eazyrest import API, JSONObject, ResponseShapeError, json_object
from eazyrest._models import _copy_json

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


def test_a_full_save_leaves_the_json_and_the_field_in_agreement() -> None:
    """The ``PUT`` gives the hook copies too."""
    obj = note()
    assert obj.words == ["b", "a"]
    with requests_mock.Mocker() as mocker:
        mocker.put(BASE + "notes/1/", status_code=204)
        obj.save(full=True)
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
        if "Refuse" in resp.headers:
            raise ValueError("refused response")
        return super().merge_response(resp, current, sent, **kwargs)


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


def test_full_save_retries_the_pending_change_after_a_hook_refusal() -> None:
    """A refused PUT leaves the fields and pending edit ready for a retry."""
    obj = note()
    obj.title = "boom"
    with requests_mock.Mocker() as mocker:
        put = mocker.put(BASE + "notes/1/", status_code=204)
        with pytest.raises(RuntimeError):
            obj.save(full=True)
        assert obj._pending_updates == {"title": "boom"}
        assert obj.words == ["b", "a"]
        obj.title = "retry"
        obj.save(full=True)
        assert put.call_count == 2
        assert put.last_request.json() == {
            "id": 1,
            "title": "retry",
            "words": ["b", "a"],
        }
        assert obj.words == ["a", "b"]


@pytest.mark.parametrize("carrier", [list, tuple, deque])
def test_a_refused_response_preserves_members_for_the_next_put(
    carrier: Callable[[list[Any]], Any],
) -> None:
    """The retry encodes the original members after the hook refuses."""
    obj = Team(
        json={
            "id": 1,
            "name": "old",
            "members": carrier([{"id": 7, "name": "before"}, 8]),
        }
    )
    members = obj.members
    obj.name = "new"
    with requests_mock.Mocker() as mocker:
        mocker.patch(
            BASE + "teams/1/",
            json={},
            headers={"Member-Name": "after", "Refuse": "yes"},
        )
        with pytest.raises(ValueError, match="refused response"):
            obj.save()
        assert obj.members is members
        assert obj.members[0].name == "before"
        put = mocker.put(BASE + "teams/1/", status_code=204)
        obj.save(full=True)
        assert put.last_request.json() == {
            "id": 1,
            "name": "new",
            "members": [7, 8],
        }


@pytest.mark.parametrize("carrier", [list, tuple, deque])
def test_a_refused_hook_result_preserves_members_for_the_next_put(
    carrier: Callable[[list[Any]], Any],
) -> None:
    """Refusal leaves the backing JSON and the decoded field in agreement."""
    obj = Team(
        json={
            "id": 1,
            "name": "old",
            "members": carrier([{"id": 7, "name": "before"}, 8]),
        }
    )
    original = obj.members
    obj.name = "new"
    with requests_mock.Mocker() as mocker:
        mocker.patch(
            BASE + "teams/1/",
            json={"id": 2},
            headers={"Member-Name": "after"},
        )
        with pytest.raises(
            ResponseShapeError, match="primary key does not match"
        ):
            obj.save()

        assert obj.json["members"] == carrier([{"id": 7, "name": "before"}, 8])
        assert obj.members is original
        assert obj.members[0].name == "before"

        put = mocker.put(BASE + "teams/1/", status_code=204)
        obj.save(full=True)
        assert put.last_request.json() == {
            "id": 1,
            "name": "new",
            "members": [7, 8],
        }


BUFFER_URL = BASE + "records/1/"


def detail_record(buffer: list[int]) -> JSONObject:
    """Return an unloaded record whose ``object_json()`` reuses a list.

    Args:
        buffer: List that the hook fills with each response's items and
            returns.

    Returns:
        A lazy record with key 1 that loads on its first read.
    """

    @json_object
    class Record(JSONObject):
        """A model whose detail hook returns the same list every time."""

        class_url = "/records/"
        id: int
        name: str
        items: list[int]

        @classmethod
        def object_json(cls, payload: Any, **kwargs: Any) -> Any:
            """Return the payload with its items in the reused list."""
            buffer[:] = payload["items"]
            return {**payload, "items": buffer}

    return Record(pk=1, api=api, write_mode="lazy")


@pytest.mark.parametrize("returned", [[1], [2]])
def test_a_detail_hook_may_reuse_a_list_it_returned(
    returned: list[int],
) -> None:
    """A field reads the latest response, and is kept if that is unchanged."""
    record: Any = detail_record([])
    with requests_mock.Mocker() as mocker:
        mocker.get(BUFFER_URL, json={"id": 1, "name": "old", "items": [1]})
        mocker.patch(
            BUFFER_URL, json={"id": 1, "name": "new", "items": returned}
        )
        previous = record.items
        record.name = "new"
        record.save()

    assert record.json["items"] == returned
    assert record.items == returned
    assert (record.items is previous) == (returned == [1])


def merge_row(buffer: list[int]) -> JSONObject:
    """Return a row whose ``merge_response()`` reuses a list.

    Args:
        buffer: List that the hook fills and returns as the items: ``[1]`` for
            a write of the name ``"first"``, and ``[2]`` otherwise. The hook
            raises after filling it for the name ``"refused"``.

    Returns:
        A lazy row with key 1 whose items are ``[0]``.
    """

    @json_object
    class Row(JSONObject):
        """A model whose write hook returns the same list every time."""

        class_url = "/rows/"
        id: int
        name: str
        items: list[int]

        def merge_response(
            self, resp: Any, current: Any, sent: Any, **kwargs: Any
        ) -> dict[str, Any]:
            """Return the sent name with the reused list as the items."""
            buffer[:] = [1 if sent["name"] == "first" else 2]
            if sent["name"] == "refused":
                raise RuntimeError("the hook refuses the response")
            return {**current, **sent, "items": buffer}

    return Row(
        json={"id": 1, "name": "start", "items": [0]},
        api=api,
        write_mode="lazy",
    )


@pytest.mark.parametrize("second", ["second", "refused"])
def test_a_write_hook_may_reuse_a_list_it_returned(second: str) -> None:
    """A later write changes the items only if its hook returns."""
    row: Any = merge_row([])
    with requests_mock.Mocker() as mocker:
        mocker.patch(BASE + "rows/1/", status_code=204)
        row.name = "first"
        row.save()
        assert row.items == [1]
        row.name = second
        if second == "refused":
            with pytest.raises(RuntimeError, match="refuses"):
                row.save()
        else:
            row.save()

    expected = [1] if second == "refused" else [2]
    assert row.json["items"] == expected
    assert row.items == expected


def test_a_write_hook_result_keeps_what_its_fields_share() -> None:
    """A list that two returned fields hold is one list in the object."""

    @json_object
    class Pair(JSONObject):
        """A model whose write hook puts one list in two fields."""

        class_url = "/pairs/"
        id: int
        name: str
        left: Any
        right: Any

        def merge_response(
            self, resp: Any, current: Any, sent: Any, **kwargs: Any
        ) -> dict[str, Any]:
            """Return the sent name with one list in both other fields."""
            child: list[int] = []
            return {
                **current,
                **sent,
                "left": {"items": child},
                "right": [child],
            }

    pair = Pair(json={"id": 1, "name": "start"}, api=api, write_mode="lazy")
    with requests_mock.Mocker() as mocker:
        mocker.patch(BASE + "pairs/1/", status_code=204)
        pair.name = "changed"
        pair.save()

    assert pair._json is not None
    assert pair._json["left"]["items"] is pair._json["right"][0]


@json_object
class Tag(JSONObject):
    """A model that a hook wrongly puts in another object's JSON."""

    class_url = "/tags/"
    id: int


Tag.register_api(api)


@json_object
class Holder(JSONObject):
    """A model whose hooks return a model object in a field."""

    class_url = "/holders/"
    id: int
    name: str
    extra: Any

    @classmethod
    def object_json(cls, payload: Any, **kwargs: Any) -> Any:
        """Return the payload with a model object as its extra."""
        return {**payload, "extra": [Tag(json={"id": 1})]}

    def merge_response(
        self, resp: Any, current: Any, sent: Any, **kwargs: Any
    ) -> dict[str, Any]:
        """Return the sent fields with a model object as the extra."""
        return {**current, **sent, "extra": [Tag(json={"id": 1})]}


Holder.register_api(api)


def test_a_write_hook_result_that_holds_a_model_is_refused() -> None:
    """The save raises, and the object and its update are as they were."""
    holder = Holder(
        json={"id": 1, "name": "a", "extra": None}, write_mode="lazy"
    )
    holder.name = "b"
    with requests_mock.Mocker() as mocker:
        mocker.patch(BASE + "holders/1/", status_code=204)
        with pytest.raises(TypeError, match="Tag object is no JSON value"):
            holder.save()
        patch = mocker.patch(BASE + "holders/1/", status_code=204)
        with pytest.raises(TypeError, match="Tag object is no JSON value"):
            holder.save()
    assert patch.last_request.json() == {"name": "b"}
    assert holder.json == {"id": 1, "name": "b", "extra": None}
    assert holder._json == {"id": 1, "name": "a", "extra": None}


def test_a_detail_hook_result_that_holds_a_model_is_refused() -> None:
    """The load raises, and the object stays unloaded."""
    holder = Holder(pk=1)
    with requests_mock.Mocker() as mocker:
        mocker.get(BASE + "holders/1/", json={"id": 1, "name": "a"})
        with pytest.raises(TypeError, match="Tag object is no JSON value"):
            _ = holder.name
    assert holder._json is None


def test_a_creation_hook_result_that_holds_a_model_is_refused() -> None:
    """create() raises after its POST, as for a model in json=."""
    with requests_mock.Mocker() as mocker:
        post = mocker.post(BASE + "holders/", json={"id": 1, "name": "a"})
        with pytest.raises(TypeError, match="Tag object is no JSON value"):
            Holder.create(name="a")
    assert post.call_count == 1
