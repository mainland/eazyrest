"""Stateful property tests of an object's local state against a server.

A rule-based state machine applies random sequences of assignments, refused key
changes, in-place changes, saves, full saves, failed and unconfirmed writes,
refreshes, pushed updates, and write-mode changes to one object, which it
loads, creates, or makes partial, and changes the values that the caller passed
to ``create()``. A write that would send a value it cannot encode fails before
sending anything. A related object with unsaved changes survives a load that
leaves its JSON as it was. A save with a file sends the changes as form fields,
which the fake server parses as Django REST Framework would.

A fake server records every write, and a model of the server, of the object's
stored JSON, and of the values that reads return predicts the outcome of each
step.

The model has the field kinds that a Django REST Framework client meets: a
related object read nested and written by key with ``write_map``, and a
write-only field that the server accepts but never returns.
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
    APIError,
    Conversion,
    FieldConversionError,
    JSONObject,
    RedirectError,
    ResponseShapeError,
    WriteMode,
    json_object,
)


class StateBase(JSONObject):
    """Base object for the state machine's model."""


BASE = "https://state.example.com"
StateBase.register_api(API(f"{BASE}/"))

DOC_URL = re.compile(r"https://state\.example\.com/docs/(\d+)/(\?.*)?$")
"""URL of a server object, whose key the fake server checks."""


@json_object
class Owner(StateBase):
    """Related model, which the machine changes but never saves."""

    class_url = "/owners/"

    id: int
    name: str


OWNER_URL = re.compile(r"https://state\.example\.com/owners/(\d+)/$")

OWNER_NAMES = {1: "one", 2: "two", 3: "three"}
"""The name of each related object, which the server never changes."""


@json_object(write_only={"secret"}, write_map={"owner": "owner_id"})
class Doc(StateBase):
    """Model with scalar, list, dict, related, and write-only fields."""

    class_url = "/docs/"

    id: int
    title: str
    count: int
    tags: list[str]
    meta: dict[str, int]
    # A bare dict is not converted, so its value is passed through as it is.
    extra: dict  # type: ignore[type-arg]
    # Converted, so a value can fail to encode.
    days: list[datetime.date]
    # Read as {"id": 1} and written as owner_id=1.
    owner: Owner
    # Accepted in writes but never returned.
    secret: str
    # Converted by the model's own table.
    hosts: list[ipaddress.IPv4Address]

    conversions: ClassVar[Mapping[Any, Conversion]] = {
        ipaddress.IPv4Address: Conversion(
            decode=lambda value, cls: cls(value),
            encode=lambda value, cls: str(value),
        )
    }


FIELDS = ("title", "count", "tags", "meta", "extra", "days", "hosts")
"""Plain fields that the machine reads and writes."""

DECLARED = (*FIELDS, "owner")
"""Every field that the server returns, other than the key."""

WORDS = st.text(alphabet="abc", max_size=3)
OWNERS = st.integers(min_value=1, max_value=3)
KEYS = st.integers(min_value=1, max_value=4)
VALUES = {
    "title": WORDS,
    "count": st.integers(min_value=-3, max_value=3),
    "tags": st.lists(WORDS, max_size=3),
    "meta": st.dictionaries(WORDS, st.integers(0, 3), max_size=3),
    "extra": st.dictionaries(
        WORDS, st.lists(st.integers(0, 3), max_size=2), max_size=2
    ),
    "days": st.lists(
        st.dates(datetime.date(2024, 1, 1), datetime.date(2024, 1, 9)).map(
            datetime.date.isoformat
        ),
        max_size=2,
    ),
    "hosts": st.lists(st.ip_addresses(v=4).map(str), max_size=2),
    "owner": OWNERS,
}
"""JSON values of each field, which the model holds."""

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


def working_json(obj: JSONObject) -> dict[str, Any] | None:
    """Return the JSON of an object that has loaded, with its pending updates.

    The object is not loaded to answer. A field that an update has queued is in
    the working JSON, so reading it does not load the object.

    Args:
        obj: Object to read.

    Returns:
        The server's JSON with the pending updates laid over it, and no
        write-only field, or ``None`` if the object has not loaded.
    """
    if vars(obj).get("_json") is None:
        return None
    return obj._working_json()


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


FAILURES: dict[str, type[Exception]] = {
    "error": APIError,
    "redirect": RedirectError,
    "shape": ResponseShapeError,
}
"""How a write fails, and the exception that it raises."""

REDIRECT_STATUSES = [300, 301, 302, 303, 307, 308]
"""Statuses of a redirect that answers a write."""


class ObjectStateMachine(RuleBasedStateMachine):
    """Compare one object's behavior with a model of its state.

    ``server`` is the model of the fake server's JSON, with the owner as its
    key, and ``server_secret`` the write-only value that the server last
    accepted. ``stored`` is the object's JSON as the model expects it, with
    the owner as its key, and ``expected`` holds the values that reads should
    return, which differ from ``stored`` for a value changed in place that has
    not been detected yet. ``pending`` names the fields assigned but not saved,
    ``pending_secret`` is the write-only value assigned but not saved, and
    ``in_place`` names the fields changed in place but not detected.

    The object's key is 1 throughout, because a key cannot change. The fake
    server answers only at that key.

    A subclass can model a subclass of ``Doc`` with more fields by setting
    the class attributes, adding rules for the new fields, and extending
    ``python_value()``.
    """

    MODEL: ClassVar[type[Doc]] = Doc
    """Model of the object, ``Doc`` or a decorated subclass of it."""

    FIELDS: ClassVar[tuple[str, ...]] = FIELDS
    """Fields that the server returns, other than the key and the owner."""

    DECLARED: ClassVar[tuple[str, ...]] = DECLARED
    """Every field that the server returns, other than the key."""

    VALUES: ClassVar[dict[str, st.SearchStrategy[Any]]] = VALUES
    """JSON values of each field in ``DECLARED``."""

    OWNED: ClassVar[tuple[str, ...]] = (
        "title",
        "count",
        "tags",
        "meta",
        "extra",
    )
    """Fields whose JSON values a caller passes to ``create()`` as they are."""

    def python_value(self, field: str, value: Any) -> Any:
        """Return the Python value whose JSON is a field's JSON value.

        Args:
            field: Name of the field.
            value: JSON value of the field.

        Returns:
            The value, as reading the field returns it.
        """
        return python_value(field, value)

    def __init__(self) -> None:
        """Start the fake server."""
        super().__init__()
        self.mocker = requests_mock.Mocker()
        self.mocker.start()
        self.mocker.get(DOC_URL, text=self.handle_get)
        self.mocker.patch(DOC_URL, text=self.handle_patch)
        self.mocker.put(DOC_URL, text=self.handle_put)
        self.mocker.post(f"{BASE}/docs/", text=self.handle_post)
        self.mocker.register_uri(
            requests_mock.ANY, OWNER_URL, text=self.handle_owner
        )
        self.mocker.register_uri(
            requests_mock.ANY,
            re.compile(r"https://evil\.example/"),
            text=self.handle_foreign,
        )
        # The status of a redirect that fails a write, and whether its
        # Location is the object's own URL ("same") or another origin.
        self.redirect: tuple[int, str] = (307, "same")
        # The key of the fake server's object.
        self.server_id = 1
        # The content of each file that a write uploaded, by form name.
        self.uploads: dict[str, bytes] = {}
        # A related object whose name was changed but not saved, and the name.
        self.dirty_owner: Owner | None = None
        self.dirty_name = ""
        self.response_mode = "full"
        # How the next write fails, or None for a successful write.
        self.failure: str | None = None
        # Messages describing requests that the server should never receive.
        self.violations: list[str] = []
        self.fake: dict[str, Any] = {}
        # What the server answers to create(), "full" or "key".
        self.create_body = "full"
        self.fake_secret: str | None = None

    def teardown(self) -> None:
        """Stop the fake server."""
        self.mocker.stop()

    def representation(self, fields: dict[str, Any]) -> dict[str, Any]:
        """Return fields of the server's object as the server reads them.

        Args:
            fields: Fields of the server's object, with the owner as its key.

        Returns:
            The fields, with the owner nested as DRF nests a related object.
        """
        result = dict(fields)
        if "owner" in result:
            key = result["owner"]
            result["owner"] = {"id": key, "name": OWNER_NAMES[key]}
        return result

    def handle_foreign(self, request: Any, context: Any) -> str:
        """Record a request to another origin, which must never be sent.

        Args:
            request: Request that the mock received.
            context: Mock response context, whose status code becomes 500.

        Returns:
            An empty body.
        """
        self.violations.append(f"{request.method} sent to {request.url}")
        context.status_code = 500
        return ""

    def handle_owner(self, request: Any, context: Any) -> str:
        """Return a related object, and refuse any write to one.

        The parent's writes send only the related object's key, and the
        machine never saves a related object, so no write reaches one.

        Args:
            request: Request that the mock received.
            context: Mock response context, whose status code becomes 405
                for a write.

        Returns:
            JSON text of the related object, or an error for a write.
        """
        match = OWNER_URL.match(request.url)
        assert match is not None
        if request.method != "GET":
            self.violations.append(f"{request.method} sent to {request.url}")
            context.status_code = 405
            return json.dumps({"detail": "Method not allowed."})
        key = int(match.group(1))
        return json.dumps({"id": key, "name": OWNER_NAMES[key]})

    def accept(self, body: dict[str, Any]) -> dict[str, Any]:
        """Check a write's keys and return its fields as the server keeps them.

        A write must send the owner under its write key and never under its
        read key. The write-only value is kept apart from the object.

        Args:
            body: JSON body of a write.

        Returns:
            The fields that the write sets, with the owner as its key and
            without the write-only value.
        """
        body = dict(body)
        if "owner" in body:
            self.violations.append(f"owner sent under its read key: {body}")
        if "owner_id" in body:
            body["owner"] = body.pop("owner_id")
        if "secret" in body:
            self.fake_secret = body.pop("secret")
        return body

    def misaddressed(self, request: Any, context: Any) -> str | None:
        """Refuse a request that names a key other than the object's.

        Args:
            request: Request that the mock received.
            context: Mock response context, whose status code becomes 404
                for a request to another key.

        Returns:
            The response text of a 404, or ``None`` if the request names the
            server object's current key.
        """
        match = DOC_URL.match(request.url)
        assert match is not None
        if int(match.group(1)) == self.server_id:
            return None
        self.violations.append(f"{request.method} sent to {request.url}")
        context.status_code = 404
        return json.dumps({"detail": "Not found."})

    def handle_get(self, request: Any, context: Any) -> str:
        """Return the fake server's object.

        Args:
            request: Request that the mock received.
            context: Mock response context, set only for a 404.

        Returns:
            JSON text of the fake server's object, with its key.
        """
        refused = self.misaddressed(request, context)
        if refused is not None:
            return refused
        return json.dumps(
            {"id": self.server_id, **self.representation(self.fake)}
        )

    def fail(self, request: Any, context: Any) -> str | None:
        """Answer a write that ``failure`` says fails before it is applied.

        A redirect names the object's own URL, with ``?moved=1``, or another
        origin, as ``redirect`` says. The save does not follow it.

        Args:
            request: Request that the mock received.
            context: Mock response context, whose status code and headers are
                set for the failure.

        Returns:
            The response text for an HTTP error or a redirect, or ``None`` if
            the write is to be applied.
        """
        if self.failure == "error":
            context.status_code = 500
            return json.dumps({"detail": "Server error"})
        if self.failure == "redirect":
            status, target = self.redirect
            context.status_code = status
            context.headers["Location"] = (
                f"{BASE}/docs/{self.server_id}/?moved=1"
                if target == "same"
                else "https://evil.example/docs/1/"
            )
            return ""
        return None

    def answer(self, request: Any, body: dict[str, Any], context: Any) -> str:
        """Answer an applied write as ``failure`` and ``response_mode`` say.

        Args:
            request: Request that the mock received.
            body: Fields that the write set, as ``accept()`` returns them.
            context: Mock response context. Its status code becomes 204 when
                ``response_mode`` is ``"empty"``.

        Returns:
            A JSON array when ``failure`` is ``"shape"``, the empty string when
            ``response_mode`` is ``"empty"``, the JSON text of the fields that
            the write set when it is ``"partial"``, the request's own body,
            write-only value included, when it is ``"echo"``, and otherwise
            the JSON text of the whole updated object.
        """
        if self.failure == "shape":
            return "[1]"
        if self.response_mode == "empty":
            context.status_code = 204
            return ""
        if self.response_mode == "partial":
            return json.dumps(self.representation(body))
        if self.response_mode == "echo":
            return json.dumps(sent_fields(request)[0])
        return json.dumps(
            {"id": self.server_id, **self.representation(self.fake)}
        )

    def handle_patch(self, request: Any, context: Any) -> str:
        """Apply a PATCH and answer it.

        A body that holds the key is a violation, because a write never sends
        one. A multipart body's form fields are applied as a JSON body's
        members are, and its files are recorded in ``uploads``.

        Args:
            request: Request that the mock received, whose JSON or multipart
                body holds the changed fields.
            context: Mock response context, which ``fail()`` and ``answer()``
                set.

        Returns:
            The response text that ``misaddressed()``, ``fail()``, or
            ``answer()`` returns.
        """
        refused = self.misaddressed(request, context)
        if refused is not None:
            return refused
        failed = self.fail(request, context)
        if failed is not None:
            return failed
        fields, files = sent_fields(request)
        self.uploads.update(files)
        body = self.accept(fields)
        if "id" in body:
            self.violations.append(f"key sent by a PATCH: {body}")
        self.fake.update(body)
        return self.answer(request, body, context)

    def handle_put(self, request: Any, context: Any) -> str:
        """Replace the whole object with a PUT and answer it.

        A field that the body lacks is removed, as an API that replaces the
        whole object on ``PUT`` would clear it, and the body's key moves the
        object to that key.

        Args:
            request: Request that the mock received, whose JSON body holds the
                whole object.
            context: Mock response context, which ``fail()`` and ``answer()``
                set.

        Returns:
            The response text that ``misaddressed()``, ``fail()``, or
            ``answer()`` returns.
        """
        refused = self.misaddressed(request, context)
        if refused is not None:
            return refused
        failed = self.fail(request, context)
        if failed is not None:
            return failed
        body = self.accept(request.json())
        self.server_id = body.pop("id", self.server_id)
        self.fake = body
        return self.answer(request, {"id": self.server_id, **body}, context)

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
        body = self.accept(request.json())
        self.server_id = body.pop("id")
        if body != self.fake:
            self.violations.append(f"create() sent {request.json()}")
        context.status_code = 201
        if self.create_body == "full":
            return json.dumps(
                {"id": self.server_id, **self.representation(self.fake)}
            )
        return json.dumps({"id": self.server_id})

    @initialize(
        data=st.data(),
        how=st.sampled_from(["load", "create-full", "create-key", "pushed"]),
        secret=st.none() | WORDS,
    )
    def create_object(
        self, data: st.DataObject, how: str, secret: str | None
    ) -> None:
        """Make an object for a server object.

        Args:
            data: Hypothesis data object that draws each field's initial value
                and, for ``"pushed"``, the fields pushed.
            how: ``"load"`` for an unloaded object, ``"create-full"`` or
                ``"create-key"`` for one that ``create()`` makes, with a
                response holding the whole object or only its key, or
                ``"pushed"`` for an unloaded object whose JSON is a pushed
                subset of the server's fields, so that it is partial.
            secret: Write-only value to pass to ``create()``, if any.
        """
        self.fake = {
            field: data.draw(self.VALUES[field]) for field in self.DECLARED
        }
        self.server: dict[str, Any] = copy.deepcopy(self.fake)
        self.stored: dict[str, Any] = copy.deepcopy(self.fake)
        self.expected: dict[str, Any] = copy.deepcopy(self.fake)
        self.server_secret: str | None = None
        self.pending: set[str] = set()
        self.pending_secret: str | None = None
        self.in_place: set[str] = set()
        self.cached: set[str] = set()
        # Whether the cached days hold a value changed in place that cannot
        # be encoded, so that every write fails before sending anything.
        self.poisoned = False
        # The values passed to create(), which the caller still holds.
        self.caller: dict[str, Any] = {}
        if how == "load":
            self.obj = self.MODEL(id=1)
            return
        if how == "pushed":
            self.obj = self.MODEL(id=1)
            fields = data.draw(st.sets(st.sampled_from(self.DECLARED)))
            pushed = self.representation(
                {name: copy.deepcopy(self.fake[name]) for name in fields}
            )
            # As for a later push, a related object may be named by its key.
            if "owner" in pushed and data.draw(st.booleans()):
                pushed["owner"] = self.fake["owner"]
            self.obj.update_from_json(pushed)
            return

        self.create_body = "full" if how == "create-full" else "key"
        # The caller passes the fields that need no conversion as the JSON
        # values themselves, so that changing them afterwards would change
        # the object's JSON if create() kept them.
        self.caller = {
            field: copy.deepcopy(self.fake[field]) for field in self.OWNED
        }
        converted = {
            field: self.python_value(field, copy.deepcopy(self.fake[field]))
            for field in self.FIELDS
            if field not in self.OWNED
        }
        extra: dict[str, Any] = {"owner": Owner(id=self.fake["owner"])}
        if secret is not None:
            extra["secret"] = secret
            self.server_secret = secret
        self.obj = self.MODEL.create(id=1, **self.caller, **converted, **extra)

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
        """Model the detection of in-place changes before a possible load.

        An object loads when its JSON is unloaded, or when it is partial and
        lacks the field that a step uses. A load queues the values changed in
        place as pending updates before it replaces the JSON. The model does
        not follow an object whose cached days cannot be encoded.

        Args:
            field: Name of the field that the step reads or assigns.
        """
        if self.poisoned:
            return

        state = working_json(self.obj)
        partial = vars(self.obj).get("_json_is_partial", False)
        if state is None or (partial and field not in state):
            self.detect_in_place_changes()

    def send_pending(self) -> None:
        """Model a PATCH of every pending update."""
        self.server.update(
            {name: copy.deepcopy(self.stored[name]) for name in self.pending}
        )
        if self.pending_secret is not None:
            self.server_secret = self.pending_secret

    def send_full(self) -> None:
        """Model a PUT of the whole object with its pending updates."""
        self.server = {
            name: copy.deepcopy(self.stored[name]) for name in self.DECLARED
        }
        if self.pending_secret is not None:
            self.server_secret = self.pending_secret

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
        self.pending_secret = None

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

    def sends(self, unchanged: bool = False) -> bool:
        """Return whether an assignment sends a write at once.

        Args:
            unchanged: Whether the assignment leaves the object's JSON as it
                is, so that it sends nothing.

        Returns:
            Whether the object is in eager mode and the assignment changes it.
        """
        return self.obj.write_mode == "eager" and not unchanged

    @rule(field=st.sampled_from(FIELDS))
    def read(self, field: str) -> None:
        """A read returns the expected value.

        Args:
            field: Name of the field to read.
        """
        self.detect_before_load(field)
        value = getattr(self.obj, field)
        if not (field == "days" and self.poisoned):
            assert value == self.python_value(field, self.expected[field])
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
            not self.poisoned
            and vars(self.obj).get("_json_is_partial", False)
            and any(
                field not in (working_json(self.obj) or {})
                for field in self.FIELDS
            )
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
        state = working_json(self.obj)
        assert state is not None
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
        after = working_json(self.obj)
        assert after is not None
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
        unchanged = self.same_assignment(field, value == self.stored[field])
        if self.poisoned and field != "days" and self.sends(unchanged):
            self.refused(
                lambda: setattr(
                    self.obj, field, self.python_value(field, value)
                )
            )
            return

        setattr(self.obj, field, self.python_value(field, value))
        self.assign_value(field, value, unchanged)
        # The assigned value replaces the one changed in place.
        if field == "days":
            self.poisoned = False

    @rule(owner=OWNERS)
    def assign_owner(self, owner: int) -> None:
        """Assign a related object, which a write sends by its key.

        As for any field, an assignment that leaves the object's JSON unchanged
        sends nothing. A load or a response holds the related object nested,
        and an assignment compares it by the key that it holds, so assigning
        the same key is unchanged. An object that has not loaded, or that lacks
        the owner, loads to compare, so the assignment is compared with the
        owner that the load brings, which ``stored`` holds.

        Args:
            owner: Key of the related object to assign.
        """
        self.detect_before_load("owner")
        unchanged = self.same_assignment(
            "owner", self.stored["owner"] == owner
        )
        if self.poisoned and self.sends(unchanged):
            self.refused(lambda: setattr(self.obj, "owner", Owner(id=owner)))
            return

        self.obj.owner = Owner(id=owner)
        self.assign_value("owner", owner, unchanged)

    @rule(secret=WORDS)
    def assign_secret(self, secret: str) -> None:
        """Assign a write-only field, which the object sends but never keeps.

        Args:
            secret: Value to assign.
        """
        if self.poisoned and self.sends():
            self.refused(lambda: setattr(self.obj, "secret", secret))
            return

        self.obj.secret = secret
        if self.obj.write_mode == "lazy":
            self.pending_secret = secret
            return

        self.detect_in_place_changes()
        self.pending_secret = secret
        self.send_pending()
        self.pending.clear()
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
        self.send_pending()
        self.pending.clear()
        self.pending_secret = None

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
        self.send_pending()
        self.pending.clear()
        self.pending_secret = None

    @rule()
    def save_full(self) -> None:
        """A full save replaces the server's object with the whole object.

        The object may be unloaded or partial, so the save must load it first
        and keep its pending changes, or the server loses the fields that the
        object did not know.
        """
        if self.poisoned:
            self.refused(lambda: self.obj.save(full=True))
            return

        self.obj.save(full=True)
        self.detect_in_place_changes()
        self.send_full()
        self.pending.clear()
        self.pending_secret = None

    @rule(data=st.data(), full=st.booleans())
    def save_fails(self, data: st.DataObject, full: bool) -> None:
        """A failed or unconfirmed save keeps every change pending.

        An HTTP error and a redirect leave the server unchanged. A save never
        follows a redirect, whatever its status and target, and raises
        ``RedirectError`` with no further request, also when it passes
        ``allow_redirects=True``. A response that is not a JSON object follows
        an applied write, but the object cannot confirm it, so the changes stay
        pending too.

        Args:
            data: Hypothesis data object that draws how the write fails:
                ``"error"`` for an HTTP error, ``"redirect"`` for a redirect,
                with its status, its target, and whether the save passes
                ``allow_redirects=True``, or ``"shape"`` for a response body
                that is not a JSON object.
            full: Whether to save with ``full=True``.
        """
        failure = data.draw(st.sampled_from(sorted(FAILURES)))
        options: dict[str, Any] = {}
        if failure == "redirect":
            status = data.draw(st.sampled_from(REDIRECT_STATUSES))
            target = data.draw(st.sampled_from(["same", "other"]))
            self.redirect = (status, target)
            if data.draw(st.booleans()):
                options["allow_redirects"] = True
        before = len(self.mocker.request_history)
        if self.poisoned:
            self.refused(
                lambda: self.obj.save(full=full, request_options=options)
            )
            return

        self.failure = failure
        try:
            self.obj.save(full=full, request_options=options)
        except FAILURES[failure]:
            raised = True
        else:
            raised = False
        finally:
            self.failure = None

        # A save with nothing pending sends nothing, and so cannot fail. A
        # full save of an unloaded or partial object loads it first.
        requests = self.mocker.request_history[before:]
        writes = [
            index
            for index, request in enumerate(requests)
            if request.method in ("PATCH", "PUT")
        ]
        if not writes:
            assert not raised
            self.detect_in_place_changes()
            return
        if full:
            assert requests[writes[0]].method == "PUT"
        # A failed write is the save's last request.
        assert raised
        assert len(requests) == writes[0] + 1

        # The save detects in-place changes before it sends anything.
        self.detect_in_place_changes()
        if failure != "shape":
            return
        if full:
            self.send_full()
        else:
            self.send_pending()

    @rule()
    def refresh(self) -> None:
        """Refresh discards every unsaved change, encodable or not."""
        self.obj.refresh()
        self.stored = copy.deepcopy(self.server)
        self.expected = copy.deepcopy(self.server)
        self.pending.clear()
        self.pending_secret = None
        self.in_place.clear()
        self.cached.clear()
        self.poisoned = False

    @rule(data=st.data(), field=st.sampled_from(DECLARED))
    def push(self, data: st.DataObject, field: str) -> None:
        """A pushed server update overrides local changes to its field.

        A push may name the related object by its key, which a later load
        replaces with the nested object, as a server's messages may differ
        from its responses.

        Args:
            data: Hypothesis data object that draws the server's new value
                and whether a related object is pushed as its key.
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
        # The pushed value replaces the one changed in place.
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

    @rule(mode=st.sampled_from(["full", "partial", "echo", "empty"]))
    def set_response_mode(self, mode: str) -> None:
        """Change how the server answers a write.

        Args:
            mode: How the server answers, ``"full"`` with the whole object,
                ``"partial"`` with the fields that the write set, ``"echo"``
                with the request's body, which holds any write-only value, or
                ``"empty"`` with no content.
        """
        self.response_mode = mode

    @invariant()
    def server_matches_model(self) -> None:
        """The fake server holds what the model says it holds."""
        assert not self.violations
        if hasattr(self, "server"):
            assert self.fake == self.server
            assert self.fake_secret == self.server_secret
            assert self.server_id == 1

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
        """The object's working JSON agrees with the model and hides secrets.

        The working JSON is the server's JSON with the pending updates laid
        over it. It is read without loading the object, so a partial object may
        lack fields. A related object may be nested or a key, so only the plain
        fields are compared.
        """
        if not hasattr(self, "obj"):
            return
        state = working_json(self.obj)
        if state is None:
            return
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


def test_unloaded_object_assigned_its_owner_sends_nothing() -> None:
    """A write that changes nothing keeps a pending write-only value pending.

    Assigning the owner that the server holds loads the unloaded object, finds
    the owner unchanged, and sends nothing, so the secret stays pending.
    """
    machine = ObjectStateMachine()
    try:
        # The draws are the server's fields, in the order of ``DECLARED``.
        machine.create_object(
            FixedData("", 0, [], {}, {}, [], [], 1), how="load", secret=None
        )
        machine.assign_secret("")
        machine.set_write_mode("eager")
        machine.assign_owner(1)
        machine.server_matches_model()
        machine.json_matches_model()
        assert machine.pending_secret == ""
        assert not any(
            request.method != "GET"
            for request in machine.mocker.request_history
        )
    finally:
        machine.teardown()


def test_invalid_assignment_keeps_an_in_place_change_unqueued() -> None:
    """A refused assignment to a missing field leaves a partial cache alone."""
    machine = ObjectStateMachine()
    try:
        machine.create_object(
            FixedData("", 0, [], {}, {}, [], [], 1, {"meta"}),
            how="pushed",
            secret=None,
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
