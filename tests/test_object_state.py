"""Stateful property tests of an object's local state against a server.

A rule-based state machine applies random sequences of assignments, in-place
changes, saves, refreshes, pushed updates, and write-mode changes to one
object, which it loads or creates, and changes the values that the caller
passed to ``create()``. A fake server records every write, and a model of the
server, of the object's stored JSON, and of the values that reads return
predicts the outcome of each step.
"""

from __future__ import annotations

import copy
import json
from typing import Any, ClassVar

import hypothesis.strategies as st
import requests_mock
from hypothesis import HealthCheck, settings
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)

from eazyrest import API, JSONObject, WriteMode, json_object


class StateBase(JSONObject):
    """Base object for the state machine's model."""


BASE = "https://state.example.com"
StateBase.register_api(API(f"{BASE}/"))

URL = "https://state.example.com/docs/1/"


@json_object
class Doc(StateBase):
    """Model with scalar, list, and dict fields."""

    class_url = "/docs/"

    id: int
    title: str
    count: int
    tags: list[str]
    meta: dict[str, int]
    # A bare dict is not converted, so its value is passed through as it is.
    extra: dict  # type: ignore[type-arg]


FIELDS = ("title", "count", "tags", "meta", "extra")
"""Fields that the machine reads and writes."""

WORDS = st.text(alphabet="abc", max_size=3)
VALUES = {
    "title": WORDS,
    "count": st.integers(min_value=-3, max_value=3),
    "tags": st.lists(WORDS, max_size=3),
    "meta": st.dictionaries(WORDS, st.integers(0, 3), max_size=3),
    "extra": st.dictionaries(
        WORDS, st.lists(st.integers(0, 3), max_size=2), max_size=2
    ),
}
"""JSON values of each field, which the model holds."""


def working_json(obj: JSONObject) -> dict[str, Any] | None:
    """Return the JSON of an object that has loaded, with its pending updates.

    The object is not loaded to answer. A field that an update has queued is in
    the working JSON, so reading it does not load the object.

    Args:
        obj: Object to read.

    Returns:
        The server's JSON with the pending updates laid over it, or ``None`` if
        the object has not loaded.
    """
    if vars(obj).get("_json") is None:
        return None
    return obj._working_json()


class ObjectStateMachine(RuleBasedStateMachine):
    """Compare one object's behavior with a model of its state.

    ``server`` is the model of the fake server's JSON. ``stored`` is the
    object's JSON as the model expects it, and ``expected`` holds the values
    that reads should return, which differ from ``stored`` for a value changed
    in place that has not been detected yet. ``pending`` names the fields
    assigned but not saved, and ``in_place`` the fields changed in place but
    not detected.
    """

    MODEL: ClassVar[type[Doc]] = Doc
    """Model of the object, ``Doc`` or a decorated subclass of it."""

    FIELDS: ClassVar[tuple[str, ...]] = FIELDS
    VALUES: ClassVar[dict[str, st.SearchStrategy[Any]]] = VALUES

    def __init__(self) -> None:
        """Start the fake server."""
        super().__init__()
        self.mocker = requests_mock.Mocker()
        self.mocker.start()
        self.mocker.get(URL, text=self.handle_get)
        self.mocker.patch(URL, text=self.handle_patch)
        self.mocker.post(f"{BASE}/docs/", text=self.handle_post)
        self.response_mode = "full"
        # Messages describing requests that the server should never receive.
        self.violations: list[str] = []
        self.fake: dict[str, Any] = {}
        # What the server answers to create(), "full" or "key".
        self.create_body = "full"

    def teardown(self) -> None:
        """Stop the fake server."""
        self.mocker.stop()

    def handle_get(self, request: Any, context: Any) -> str:
        """Return the fake server's object.

        Args:
            request: Request that the mock received, which is ignored.
            context: Mock response context, which is left unchanged.

        Returns:
            JSON text of the fake server's object, with ``id`` 1.
        """
        return json.dumps({"id": 1, **self.fake})

    def answer(self, request: Any, body: dict[str, Any], context: Any) -> str:
        """Answer an applied write as ``response_mode`` says.

        Args:
            request: Request that the mock received.
            body: Fields that the write set, as ``accept()`` returns them.
            context: Mock response context. Its status code becomes 204 when
                ``response_mode`` is ``"empty"``.

        Returns:
            The empty string when ``response_mode`` is ``"empty"``, the JSON
            text of the request body when it is ``"partial"``, and otherwise
            the JSON text of the whole updated object.
        """
        if self.response_mode == "empty":
            context.status_code = 204
            return ""
        if self.response_mode == "partial":
            return json.dumps(body)
        return json.dumps({"id": 1, **self.fake})

    def handle_patch(self, request: Any, context: Any) -> str:
        """Apply a PATCH and answer it.

        Args:
            request: Request that the mock received, whose JSON body holds the
                changed fields.
            context: Mock response context, which ``answer()`` sets.

        Returns:
            The response text that ``answer()`` returns.
        """
        body = request.json()
        self.fake.update(body)
        return self.answer(request, body, context)

    def handle_post(self, request: Any, context: Any) -> str:
        """Answer the creation of the server's object.

        Args:
            request: Request that the mock received, whose JSON body holds the
                created fields.
            context: Mock response context, whose status code becomes 201.

        Returns:
            JSON text of the whole object when ``create_body`` is ``"full"``,
            and otherwise of its key only.
        """
        body = request.json()
        assert body.pop("id") == 1
        if body != self.fake:
            self.violations.append(f"create() sent {request.json()}")
        context.status_code = 201
        if self.create_body == "full":
            return json.dumps({"id": 1, **self.fake})
        return json.dumps({"id": 1})

    @initialize(
        data=st.data(),
        how=st.sampled_from(["load", "create-full", "create-key"]),
    )
    def create_object(self, data: st.DataObject, how: str) -> None:
        """Make an object for a server object, by loading or creating it.

        Args:
            data: Hypothesis data object that draws each field's initial value.
            how: ``"load"`` for an unloaded object, or ``"create-full"`` or
                ``"create-key"`` for one that ``create()`` makes, with a
                response holding the whole object or only its key.
        """
        self.fake = {
            field: data.draw(self.VALUES[field]) for field in self.FIELDS
        }
        self.server: dict[str, Any] = copy.deepcopy(self.fake)
        self.stored: dict[str, Any] = copy.deepcopy(self.fake)
        self.expected: dict[str, Any] = copy.deepcopy(self.fake)
        self.pending: set[str] = set()
        self.in_place: set[str] = set()
        self.cached: set[str] = set()
        # The values passed to create(), which the caller still holds.
        self.caller: dict[str, Any] = {}
        if how == "load":
            self.obj = self.MODEL(id=1)
            return

        self.caller = copy.deepcopy(self.fake)
        self.create_body = "full" if how == "create-full" else "key"
        self.obj = self.MODEL.create(id=1, **self.caller)

    def detect_in_place_changes(self) -> None:
        """Model the detection of in-place changes as pending updates.

        A change that leaves the value as it was, such as setting a key to
        the value that it already has, is no change.
        """
        for field in self.in_place:
            if self.expected[field] != self.stored[field]:
                self.stored[field] = copy.deepcopy(self.expected[field])
                self.pending.add(field)
        self.in_place.clear()

    def detect_before_load(self, field: str) -> None:
        """Queue in-place edits before a missing field triggers a load.

        Args:
            field: Name of the field that the step reads or assigns.
        """
        state = working_json(self.obj)
        partial = vars(self.obj).get("_json_is_partial", False)
        if state is None or (partial and field not in state):
            self.detect_in_place_changes()

    def send_pending(self) -> None:
        """Model a PATCH of every pending update."""
        self.server.update(
            {name: copy.deepcopy(self.stored[name]) for name in self.pending}
        )

    def assign_value(self, field: str, value: Any, unchanged: bool) -> None:
        """Model an assignment in the current write mode.

        Args:
            field: Name of the field assigned.
            value: JSON value of the assignment, as ``stored`` holds it.
            unchanged: Whether the object sees no change, and so sends
                nothing.
        """
        self.cached.discard(field)
        self.in_place.discard(field)
        self.expected[field] = copy.deepcopy(value)
        if unchanged:
            return

        self.stored[field] = copy.deepcopy(value)
        self.pending.add(field)
        if self.obj.write_mode == "lazy":
            return

        # An eager assignment sends earlier changes with its own.
        self.detect_in_place_changes()
        self.send_pending()
        self.pending.clear()

    def same_assignment(self, field: str, same: bool) -> bool:
        """Return whether an assignment leaves the object's JSON as it is.

        A pending update is in the JSON but not on the server. In eager mode,
        assigning the value that such an update holds still sends it, so the
        assignment is unchanged only when no update to the field is pending. In
        lazy mode, an assignment of the stored value is no change.

        Args:
            field: Name of the field assigned.
            same: Whether the assigned value equals the stored one.

        Returns:
            Whether the object sees no change, and so sends nothing.
        """
        return same and not (
            self.obj.write_mode == "eager" and field in self.pending
        )

    @rule(field=st.sampled_from(FIELDS))
    def read(self, field: str) -> None:
        """A read returns the expected value.

        Args:
            field: Name of the field to read.
        """
        self.detect_before_load(field)
        assert getattr(self.obj, field) == self.expected[field]
        self.cached.add(field)

    @rule(data=st.data(), field=st.sampled_from(FIELDS))
    def assign(self, data: st.DataObject, field: str) -> None:
        """Assign a field in the current write mode.

        Args:
            data: Hypothesis data object that draws the new value.
            field: Name of the field to assign.
        """
        value = data.draw(self.VALUES[field])
        self.detect_before_load(field)
        unchanged = self.same_assignment(field, value == self.stored[field])
        setattr(self.obj, field, copy.deepcopy(value))
        self.assign_value(field, value, unchanged)

    @precondition(lambda self: "tags" in self.cached)
    @rule(word=WORDS)
    def append_tag(self, word: str) -> None:
        """Change a cached list in place.

        Args:
            word: Tag to append to the object's ``tags`` list.
        """
        self.obj.tags.append(word)
        self.expected["tags"].append(word)
        self.in_place.add("tags")

    @precondition(lambda self: "meta" in self.cached)
    @rule(key=WORDS, value=st.integers(0, 3))
    def set_meta(self, key: str, value: int) -> None:
        """Change a cached dict in place.

        Args:
            key: Key to set in the object's ``meta`` dict.
            value: Value to store under ``key``.
        """
        self.obj.meta[key] = value
        self.expected["meta"][key] = value
        self.in_place.add("meta")

    @precondition(lambda self: bool(self.caller))
    @rule(word=WORDS, key=WORDS)
    def change_caller_values(self, word: str, key: str) -> None:
        """Changing the values passed to ``create()`` changes nothing else.

        Args:
            word: Tag to append to the caller's ``tags`` list.
            key: Key to set in the caller's ``meta`` and ``extra`` dicts.
        """
        self.caller["tags"].append(word)
        self.caller["meta"][key] = 99
        self.caller["extra"][key] = [99]
        for items in self.caller["extra"].values():
            items.append(98)

    @rule()
    def save(self) -> None:
        """Save sends every change, including those made in place."""
        self.obj.save()
        self.detect_in_place_changes()
        self.send_pending()
        self.pending.clear()

    @rule()
    def refresh(self) -> None:
        """Refresh discards every unsaved change."""
        self.obj.refresh()
        self.stored = copy.deepcopy(self.server)
        self.expected = copy.deepcopy(self.server)
        self.pending.clear()
        self.in_place.clear()
        self.cached.clear()

    @rule(data=st.data(), field=st.sampled_from(FIELDS))
    def push(self, data: st.DataObject, field: str) -> None:
        """A pushed server update overrides local changes to its field.

        Args:
            data: Hypothesis data object that draws the server's new value.
            field: Name of the field that the server updates.
        """
        value = data.draw(self.VALUES[field])
        self.fake[field] = copy.deepcopy(value)
        self.server[field] = copy.deepcopy(value)
        self.obj.update_from_json({field: copy.deepcopy(value)})
        self.stored[field] = copy.deepcopy(value)
        self.expected[field] = copy.deepcopy(value)
        self.pending.discard(field)
        self.in_place.discard(field)
        self.cached.discard(field)

    @rule(mode=st.sampled_from(["lazy", "eager"]))
    def set_write_mode(self, mode: WriteMode) -> None:
        """Switching modes sends nothing by itself.

        Args:
            mode: Write mode to switch the object to, ``"lazy"`` or
                ``"eager"``.
        """
        self.obj.set_write_mode(mode)

    @rule(mode=st.sampled_from(["full", "partial", "empty"]))
    def set_response_mode(self, mode: str) -> None:
        """Change how the server answers a PATCH.

        Args:
            mode: How the server answers, ``"full"`` with the whole object,
                ``"partial"`` with the changed fields, or ``"empty"`` with no
                content.
        """
        self.response_mode = mode

    @invariant()
    def server_matches_model(self) -> None:
        """The fake server holds what the model says it holds."""
        assert not self.violations
        if hasattr(self, "server"):
            assert self.fake == self.server

    @invariant()
    def json_matches_model(self) -> None:
        """Known fields agree with the model of stored and pending JSON."""
        if not hasattr(self, "obj"):
            return
        state = working_json(self.obj)
        if state is None:
            return
        for field in self.FIELDS:
            if field in state:
                assert state[field] == self.stored[field]


ObjectStateMachine.TestCase.settings = settings(
    max_examples=200,
    stateful_step_count=30,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
test_object_state = ObjectStateMachine.TestCase
