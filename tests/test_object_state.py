"""Stateful property tests of an object's local state against a server.

A rule-based state machine applies random sequences of assignments, in-place
changes, saves, refreshes, pushed updates, and write-mode changes to one
object, which it loads or creates, and changes the values that the caller
passed to ``create()``. A fake server records every write, and a model of the
server, of the object's stored JSON, and of the values that reads return
predicts the outcome of each step. A detail load keeps an edited related
object when its stored representation stays the same.
"""

from __future__ import annotations

import copy
import datetime
import email
import email.message
import ipaddress
import json
import re
from collections.abc import Callable, Mapping
from typing import Any, ClassVar

import hypothesis.strategies as st
import pytest
import requests_mock
from hypothesis import HealthCheck, settings
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)

from eazyrest import (
    API,
    Conversion,
    FieldConversionError,
    JSONObject,
    WriteMode,
    json_object,
)


class StateBase(JSONObject):
    """Base object for the state machine's model."""


StateBase.register_api(API("https://state.example.com/"))

URL = "https://state.example.com/docs/1/"


@json_object
class Owner(StateBase):
    """Related model, which the machine changes but never saves."""

    class_url = "/owners/"

    id: int
    name: str


OWNER_URL = re.compile(r"https://state\.example\.com/owners/(\d+)/$")

OWNER_NAMES = {1: "one", 2: "two", 3: "three"}
"""The name of each related object, which the server never changes."""


@json_object(write_map={"owner": "owner_id"}, write_only={"secret"})
class Doc(StateBase):
    """Model with scalar, list, and dict fields."""

    class_url = "/docs/"

    id: int
    title: str
    count: int
    secret: str
    tags: list[str]
    meta: dict[str, int]
    # A bare dict is not converted, so its value is passed through as it is.
    days: list[datetime.date]
    owner: Owner
    extra: dict  # type: ignore[type-arg]
    # Converted by the model's own table.
    hosts: list[ipaddress.IPv4Address]

    conversions: ClassVar[Mapping[Any, Conversion]] = {
        ipaddress.IPv4Address: Conversion(
            decode=lambda value, cls: cls(value),
            encode=lambda value, cls: str(value),
        )
    }


FIELDS = ("title", "count", "tags", "meta", "extra", "days", "hosts")
"""Fields that the machine reads and writes."""

WORDS = st.text(alphabet="abc", max_size=3)
KEYS = st.integers(min_value=1, max_value=4)
VALUES = {
    "days": st.lists(
        st.dates(datetime.date(2024, 1, 1), datetime.date(2024, 1, 9)).map(
            datetime.date.isoformat
        ),
        max_size=2,
    ),
    "hosts": st.lists(st.ip_addresses(v=4).map(str), max_size=2),
    "owner": st.integers(min_value=1, max_value=3),
    "title": WORDS,
    "count": st.integers(min_value=-3, max_value=3),
    "tags": st.lists(WORDS, max_size=3),
    "meta": st.dictionaries(WORDS, st.integers(0, 3), max_size=3),
    "extra": st.dictionaries(
        WORDS, st.lists(st.integers(0, 3), max_size=2), max_size=2
    ),
}


BAD_VALUES: dict[str, Any] = {
    "tags": 5,
    "days": [datetime.datetime(2024, 1, 2, 3)],  # noqa: DTZ001
}
"""A value of each converted collection field that cannot be encoded."""


def python_value(field: str, value: Any) -> Any:
    """Return the Python value whose JSON is a field's JSON value.

    Args:
        field: Name of the field.
        value: JSON value of the field.

    Returns:
        The value, with the ISO 8601 strings of ``days`` as dates and the
        addresses of ``hosts`` as ``IPv4Address`` objects.
    """
    if field == "days":
        return [datetime.date.fromisoformat(day) for day in value]
    if field == "hosts":
        return [ipaddress.IPv4Address(host) for host in value]
    return copy.deepcopy(value)


FORM_INTEGERS = frozenset({"id", "count", "owner_id"})
"""Form fields whose text the server reads as an integer."""

FORM_LISTS = frozenset({"tags", "days", "hosts"})
"""Form fields that the server reads as a list of their repeated values."""


def sent_fields(request: Any) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Return the fields and files of a write, as the server reads them.

    A JSON body's members are its fields. A multipart body's form fields
    are text, which the server reads back by each field's type, as Django
    REST Framework's serializers do: a repeated field is a list, and the
    key, count, and owner are integers.

    Args:
        request: Request that the mock received.

    Returns:
        The write's fields, and the content of each uploaded file by name.
    """
    content_type = request.headers.get("Content-Type", "")
    if not content_type.startswith("multipart/form-data"):
        return request.json(), {}

    message = email.message_from_bytes(
        b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + request.body
    )
    payload = message.get_payload()
    assert isinstance(payload, list)
    text: dict[str, list[str]] = {}
    files: dict[str, bytes] = {}
    for part in payload:
        assert isinstance(part, email.message.Message)
        name = str(part.get_param("name", header="content-disposition"))
        content = part.get_payload(decode=True)
        assert isinstance(content, bytes)
        if part.get_filename() is not None:
            files[name] = content
        else:
            text.setdefault(name, []).append(content.decode())

    fields: dict[str, Any] = {}
    for name, values in text.items():
        if name in FORM_LISTS:
            fields[name] = values
        elif name in FORM_INTEGERS:
            fields[name] = int(values[-1])
        else:
            fields[name] = values[-1]
    return fields, files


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
    FIELDS: ClassVar[tuple[str, ...]] = FIELDS
    VALUES: ClassVar[dict[str, st.SearchStrategy[Any]]] = VALUES

    def __init__(self) -> None:
        """Start the fake server."""
        super().__init__()
        self.mocker = requests_mock.Mocker()
        self.mocker.start()
        self.mocker.get(OWNER_URL, text=self.handle_owner)
        self.dirty_owner: Owner | None = None
        self.dirty_name: str | None = None
        self.mocker.get(URL, text=self.handle_get)
        self.mocker.patch(URL, text=self.handle_patch)
        self.mocker.put(URL, text=self.handle_put)
        self.uploads: dict[str, bytes] = {}
        self.fake_secret: str | None = None
        self.response_mode = "full"

    def teardown(self) -> None:
        """Stop the fake server."""
        self.mocker.stop()

    def representation(self, fields: dict[str, Any]) -> dict[str, Any]:
        """Embed each related object in a server response.

        Args:
            fields: Stored fields, with the owner represented by its key.

        Returns:
            A copy with the owner's key and name when it is present.
        """
        result = dict(fields)
        if "owner" in result:
            key = result["owner"]
            result["owner"] = {"id": key, "name": OWNER_NAMES[key]}
        return result

    def handle_owner(self, request: Any, context: Any) -> str:
        """Return the related object for a detail GET.

        Args:
            request: Mock request for the owner's URL.
            context: Mock response context.

        Returns:
            The owner's key and name as JSON text.
        """
        match = OWNER_URL.match(request.url)
        assert match is not None
        key = int(match.group(1))
        return json.dumps({"id": key, "name": OWNER_NAMES[key]})

    def handle_get(self, request: Any, context: Any) -> str:
        """Return the fake server's object.

        Args:
            request: Request that the mock received, which is ignored.
            context: Mock response context, which is left unchanged.

        Returns:
            JSON text of the fake server's object, with ``id`` 1.
        """
        return json.dumps({"id": 1, **self.representation(self.fake)})

    def handle_patch(self, request: Any, context: Any) -> str:
        """Apply a PATCH and answer it as ``response_mode`` says.

        Args:
            request: Request that the mock received, whose JSON or multipart
                body holds the changed fields.
            context: Mock response context. Its status code becomes 204 when
                ``response_mode`` is ``"empty"``.

        Returns:
            The empty string when ``response_mode`` is ``"empty"``, the JSON
            text of the request body when it is ``"partial"``, and otherwise
            the JSON text of the whole updated object.
        """
        body, files = sent_fields(request)
        self.uploads.update(files)
        assert "owner" not in body
        if "owner_id" in body:
            body["owner"] = body.pop("owner_id")
        if "secret" in body:
            self.fake_secret = body.pop("secret")
        self.fake.update(body)
        if self.response_mode == "empty":
            context.status_code = 204
            return ""
        if self.response_mode == "partial":
            return json.dumps(body)
        return json.dumps({"id": 1, **self.representation(self.fake)})

    def handle_put(self, request: Any, context: Any) -> str:
        """Replace the server record with the submitted fields."""
        body = request.json()
        assert body.pop("id") == 1
        assert "owner" not in body
        body["owner"] = body.pop("owner_id")
        if "secret" in body:
            self.fake_secret = body.pop("secret")
        self.fake.clear()
        self.fake.update(body)
        if self.response_mode == "empty":
            context.status_code = 204
            return ""
        if self.response_mode == "partial":
            return json.dumps(body)
        return json.dumps({"id": 1, **self.representation(body)})

    @initialize(
        data=st.data(),
        how=st.sampled_from(["load", "create-full", "create-key", "pushed"]),
    )
    def create_object(self, data: st.DataObject, how: str) -> None:
        """Make an object for a server object, by loading or creating it.

        Args:
            data: Hypothesis data object that draws each field's initial value.
            how: Start unloaded, create with a full or key-only POST response,
                or receive a pushed subset of the server fields.
        """
        self.server_secret: str | None = None
        self.pending_secret: str | None = None
        self.fake: dict[str, Any] = {
            field: data.draw(self.VALUES[field])
            for field in (*self.FIELDS, "owner")
        }
        self.server: dict[str, Any] = copy.deepcopy(self.fake)
        self.stored: dict[str, Any] = copy.deepcopy(self.fake)
        self.expected: dict[str, Any] = copy.deepcopy(self.fake)
        self.pending: set[str] = set()
        self.in_place: set[str] = set()
        self.cached: set[str] = set()
        self.poisoned = False
        self.caller: dict[str, Any] = {}
        if how == "load":
            self.obj = self.MODEL(id=1)
            return

        if how == "pushed":
            self.obj = self.MODEL(id=1)
            fields = data.draw(
                st.sets(st.sampled_from((*self.FIELDS, "owner")))
            )
            payload = self.representation({k: self.fake[k] for k in fields})
            if "owner" in payload and data.draw(st.booleans()):
                payload["owner"] = self.fake["owner"]
            self.obj.update_from_json(payload)
            return
        self.caller = copy.deepcopy(self.fake)
        self.create_body = how
        self.server_secret = "initial"
        self.mocker.post(
            "https://state.example.com/docs/", text=self.handle_post
        )
        creation_fields = dict(self.caller)
        creation_fields["days"] = python_value("days", self.caller["days"])
        creation_fields["owner"] = Owner(id=self.caller["owner"])
        self.obj = self.MODEL.create(
            id=1, secret=self.server_secret, **creation_fields
        )

    def handle_post(self, request: Any, context: Any) -> str:
        """Store the fields sent at creation and return the chosen response.

        Args:
            request: Mock request holding the JSON sent to the server.
            context: Mock response context whose status becomes 201.

        Returns:
            The whole object or its key as JSON text.
        """
        body = request.json()
        assert "owner" not in body
        if "owner_id" in body:
            body["owner"] = body.pop("owner_id")
        assert body.pop("id") == 1
        self.fake_secret = body.pop("secret")
        self.fake = body
        context.status_code = 201
        if self.create_body == "create-full":
            return json.dumps({"id": 1, **self.representation(self.fake)})
        return json.dumps({"id": 1})

    def detect_in_place_changes(self) -> None:
        """Model the detection of in-place changes as pending updates."""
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
        if vars(self.obj)["_json"] is None or (
            vars(self.obj)["_json_is_partial"] and field not in self.obj.json
        ):
            self.detect_in_place_changes()

    @rule(field=st.sampled_from(FIELDS))
    def read(self, field: str) -> None:
        """A read returns the expected value.

        Args:
            field: Name of the field to read.
        """
        self.detect_before_load(field)
        value = getattr(self.obj, field)
        if not (field == "days" and self.poisoned):
            assert value == python_value(field, self.expected[field])
        self.cached.add(field)

    @rule()
    def read_owner(self) -> None:
        """A related object read nested has the expected key."""
        self.detect_before_load("owner")
        assert self.obj.owner.pk == self.expected["owner"]

    @rule(name=WORDS)
    def modify_owner(self, name: str) -> None:
        """Change the related object's name without saving it.

        Args:
            name: New name of the related object.
        """
        self.detect_before_load("owner")
        owner = self.obj.owner
        owner.set_write_mode("lazy")
        owner.name = name
        self.dirty_owner = owner
        self.dirty_name = name

    @precondition(
        lambda self: (
            self.obj._json is not None
            and self.obj._json_is_partial
            and any(field not in self.obj.json for field in self.FIELDS)
        )
    )
    @rule(name=st.none() | WORDS)
    def load_through_partial_read(self, name: str | None) -> None:
        """A load keeps a related object whose JSON it does not change.

        Reading a field that a partial object lacks loads the object. A
        related object read before the load is kept, with any change made to
        it, exactly when the load leaves the related object's JSON as it was.

        Args:
            name: New name to give the related object before the load, or
                ``None`` to leave it unchanged.
        """
        state = self.obj.json
        field = next(field for field in self.FIELDS if field not in state)
        owner = None
        if "owner" in state:
            owner = self.obj.owner
            if name is not None:
                self.modify_owner(name)
        owner_json = copy.deepcopy(state.get("owner"))

        self.read(field)

        if owner is None:
            return
        kept = self.obj._field_cache.get("owner") is owner
        after = self.obj.json
        assert kept == (after.get("owner") == owner_json)

    @invariant()
    def dirty_owner_keeps_its_change(self) -> None:
        """A changed related object that the object holds keeps its change."""
        owner = self.dirty_owner
        if owner is None:
            return
        held = self.obj._field_cache.get("owner") is owner
        if held:
            assert owner._pending_updates == {"name": self.dirty_name}

    @rule(data=st.data(), field=st.sampled_from(FIELDS))
    def assign(self, data: st.DataObject, field: str) -> None:
        """Assign a field in the current write mode.

        Args:
            data: Hypothesis data object that draws the new value.
            field: Name of the field to assign.
        """
        value = data.draw(self.VALUES[field])
        self.detect_before_load(field)
        unchanged = value == self.stored[field] and not (
            self.obj.write_mode == "eager" and field in self.pending
        )
        if (
            self.poisoned
            and field != "days"
            and (self.obj.write_mode == "eager" and not unchanged)
        ):
            self.refused(
                lambda: setattr(self.obj, field, python_value(field, value))
            )
            return
        setattr(self.obj, field, python_value(field, value))
        if field == "days":
            self.poisoned = False
        self.cached.discard(field)
        self.in_place.discard(field)
        self.expected[field] = copy.deepcopy(value)
        if unchanged:
            return

        if self.obj.write_mode == "lazy":
            self.stored[field] = copy.deepcopy(value)
            self.pending.add(field)
            return

        # An eager assignment sends earlier changes with its own.
        self.detect_in_place_changes()
        self.stored[field] = copy.deepcopy(value)
        self.pending.add(field)
        if self.pending_secret is not None:
            self.server_secret = self.pending_secret
        self.server.update(
            {name: copy.deepcopy(self.stored[name]) for name in self.pending}
        )
        self.pending.clear()
        self.pending_secret = None

    @rule(secret=WORDS)
    def assign_secret(self, secret: str) -> None:
        """A write-only assignment reaches the server on the next write."""
        if self.obj.write_mode == "eager" and self.poisoned:
            self.refused(lambda: setattr(self.obj, "secret", secret))
            return
        self.obj.secret = secret
        self.pending_secret = secret
        if self.obj.write_mode == "eager":
            self.detect_in_place_changes()
            self.server.update(
                {
                    name: copy.deepcopy(self.stored[name])
                    for name in self.pending
                }
            )
            self.pending.clear()
            self.server_secret = secret
            self.pending_secret = None

    @rule(key=KEYS)
    def change_key(self, key: int) -> None:
        """Assign a primary key, which is refused unless it is the object's.

        Nothing is sent, and the object is as it was. The object does not load
        or detect changes made in place either.

        Args:
            key: Primary key to assign.
        """
        before = len(self.mocker.request_history)
        state = copy.deepcopy(vars(self.obj)["_pending_updates"])
        if key == 1:
            self.obj.id = key
        else:
            with pytest.raises(AttributeError, match="cannot change"):
                self.obj.id = key
        assert len(self.mocker.request_history) == before
        assert vars(self.obj)["_pending_updates"] == state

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

    def form_ready(self) -> bool:
        """Return whether every pending value can be sent as a form field.

        A form field holds text, and a list as repeated fields, so a mapping
        and an empty list cannot be sent.

        Returns:
            Whether a multipart write can hold every pending update.
        """
        values = [self.stored[name] for name in self.pending]
        return not any(
            isinstance(value, dict) or value == [] for value in values
        )

    @rule(content=st.binary(max_size=8))
    def save_with_file(self, content: bytes) -> None:
        """Save with a file, which sends the changes as form fields.

        The save detects in-place changes first, as every save does, and
        raises ``TypeError`` before sending anything if a pending value
        cannot be a form field. The changes then stay pending.

        Args:
            content: Content of the uploaded file.
        """
        upload = {"upload": ("upload.bin", content)}
        if self.poisoned:
            self.refused(lambda: self.obj.save(files=upload))
            return

        before = len(self.mocker.request_history)
        self.detect_in_place_changes()
        if not self.form_ready():
            with pytest.raises(TypeError, match="form field"):
                self.obj.save(files=upload)
            assert len(self.mocker.request_history) == before
            return

        self.obj.save(files=upload)
        assert self.uploads.pop("upload") == content
        self.record_saved_fields()

    def refused(self, step: Callable[[], object]) -> None:
        """Check that a step fails on the poisoned days and sends nothing.

        The write includes the in-place change to days, which cannot be
        encoded. The refusal leaves every change as it was.

        Args:
            step: Step that would send a write.
        """
        before = len(self.mocker.request_history)
        with pytest.raises(FieldConversionError, match=r"Doc\.days"):
            step()
        assert len(self.mocker.request_history) == before

    @rule(field=st.sampled_from(sorted(BAD_VALUES)))
    def assign_bad(self, field: str) -> None:
        """Assigning a value that cannot be encoded changes nothing.

        The assignment checks the value before any load or write.

        Args:
            field: Name of the converted collection field to assign.
        """
        before = len(self.mocker.request_history)
        state = copy.deepcopy(self.obj._json)
        pending = copy.deepcopy(self.obj._pending_updates)
        cached = dict(self.obj._field_cache)
        with pytest.raises(FieldConversionError, match=rf"Doc\.{field}"):
            setattr(self.obj, field, BAD_VALUES[field])

        assert len(self.mocker.request_history) == before
        assert self.obj._json == state
        assert self.obj._pending_updates == pending
        assert self.obj._field_cache.keys() == cached.keys()
        assert all(
            self.obj._field_cache[name] is value
            for name, value in cached.items()
        )

    @precondition(
        lambda self: (
            "days" in self.cached
            and not self.poisoned
            and not vars(self.obj).get("_json_is_partial", False)
        )
    )
    @rule()
    def poison_days(self) -> None:
        """Change the cached days in place to a value that cannot be encoded.

        A datetime is a date, so the list accepts it, but a date field cannot
        write it. Only a complete object is poisoned, so that no read loads
        it, because a load detects the change too.
        """
        self.obj.days.append(datetime.datetime(2024, 1, 2, 3))  # noqa: DTZ001
        self.poisoned = True

    @rule()
    def save(self) -> None:
        """Save sends every change, including those made in place."""
        if self.poisoned:
            self.refused(self.obj.save)
            return
        self.obj.save()
        self.detect_in_place_changes()
        self.record_saved_fields()

    def record_saved_fields(self) -> None:
        """Apply a successful partial write to the expected server state."""
        if self.pending_secret is not None:
            self.server_secret = self.pending_secret
        self.server.update(
            {name: copy.deepcopy(self.stored[name]) for name in self.pending}
        )
        self.pending.clear()
        self.pending_secret = None

    @rule()
    def save_full(self) -> None:
        """Replace the whole server record, retaining every pending edit."""
        if self.poisoned:
            self.refused(lambda: self.obj.save(full=True))
            return
        self.obj.save(full=True)
        self.detect_in_place_changes()
        self.server = copy.deepcopy(self.stored)
        if self.pending_secret is not None:
            self.server_secret = self.pending_secret
        self.pending.clear()
        self.pending_secret = None

    @rule()
    def refresh(self) -> None:
        """Refresh discards every unsaved change."""
        self.obj.refresh()
        self.stored = copy.deepcopy(self.server)
        self.expected = copy.deepcopy(self.server)
        self.pending.clear()
        self.pending_secret = None
        self.in_place.clear()
        self.cached.clear()
        self.poisoned = False

    @rule(data=st.data(), field=st.sampled_from((*FIELDS, "owner")))
    def push(self, data: st.DataObject, field: str) -> None:
        """A pushed server update overrides local changes to its field.

        Args:
            data: Hypothesis data object that draws the server's new value.
            field: Name of the field that the server updates.
        """
        value = data.draw(self.VALUES[field])
        self.fake[field] = copy.deepcopy(value)
        self.server[field] = copy.deepcopy(value)
        pushed = self.representation({field: copy.deepcopy(value)})
        if field == "owner" and data.draw(st.booleans()):
            pushed["owner"] = value
        self.obj.update_from_json(pushed)
        self.stored[field] = copy.deepcopy(value)
        self.expected[field] = copy.deepcopy(value)
        self.pending.discard(field)
        self.in_place.discard(field)
        self.cached.discard(field)
        if field == "days":
            self.poisoned = False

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
        if hasattr(self, "fake"):
            assert self.fake == self.server
            assert self.fake_secret == self.server_secret

    @invariant()
    def key_matches_model(self) -> None:
        """The object has its key and its URL, which read without a load."""
        if not hasattr(self, "obj"):
            return
        before = len(self.mocker.request_history)
        assert self.obj.pk == 1
        assert self.obj.url == "/docs/1/"
        assert len(self.mocker.request_history) == before

    @invariant()
    def json_matches_model(self) -> None:
        """Known fields agree with the model of stored and pending JSON."""
        if not hasattr(self, "obj") or vars(self.obj)["_json"] is None:
            return
        state = self.obj.json
        assert "secret" not in state
        for field in self.FIELDS:
            if field in state:
                assert state[field] == self.stored[field]


class FixedData:
    """Stand-in for a Hypothesis data object that draws given values."""

    def __init__(self, *values: Any) -> None:
        """Hold the values to draw, in order.

        Args:
            *values: The value of each draw.
        """
        self.values = list(values)

    def draw(self, strategy: st.SearchStrategy[Any]) -> Any:
        """Return the next value, whatever the strategy.

        Args:
            strategy: Strategy that a data object would draw from.

        Returns:
            The next given value.
        """
        return self.values.pop(0)


def test_invalid_assignment_keeps_an_in_place_change_unqueued() -> None:
    """A refused assignment to a missing field leaves a partial cache alone."""
    machine = ObjectStateMachine()
    try:
        machine.create_object(
            FixedData("", 0, [], {}, {}, [], [], 1, {"meta"}),
            how="pushed",
        )
        machine.read("meta")
        machine.set_meta("", 0)
        machine.assign_bad("days")
        machine.json_matches_model()
        machine.read("meta")
    finally:
        machine.teardown()


ObjectStateMachine.TestCase.settings = settings(
    max_examples=200,
    stateful_step_count=30,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
test_object_state = ObjectStateMachine.TestCase
