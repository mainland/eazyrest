"""The private alias of the key is no field name.

The key's private alias ``_pk`` is another name of the key's property. A query,
a creation, and an upload send it as given.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import unquote, urlsplit

import pytest
import requests_mock

from eazyrest import (
    API,
    FieldConversionError,
    JSONObject,
    json_object,
)

URL = "https://names.example/"


class Base(JSONObject):
    """Models served by the mocked API."""


Base.register_api(API(URL))


@json_object(
    field_map={
        "title": "t__in",
        "stamp": "d__range",
        "deep": "a__b",
        "tags": "Tags",
    },
    write_map={"title": "t__range"},
)
class Keyed(Base):
    """Fields whose keys end in a lookup, or hold ``__``."""

    class_url = "/keyed/"
    id: int
    title: str
    stamp: str
    deep: str
    tags: list[str]
    opt__in: str
    opt__range: str


@json_object
class User(Base):
    """A model that a relation names."""

    class_url = "/users/"
    id: int


@json_object(
    field_map={"id": "postId", "owner": "ownerId"},
    write_map={"id": "postId_w"},
)
class Posted(Base):
    """A key whose JSON key, write key, and field name all differ."""

    class_url = "/posted/"
    id: int
    owner: User


class Seen:
    """The requests of a call."""

    def __init__(self, mocker: Any) -> None:
        """Hold the mocker that records them."""
        self.mocker = mocker

    @property
    def requests(self) -> list[Any]:
        """Return the requests sent so far."""
        return list(self.mocker.request_history)

    def queries(self) -> list[str]:
        """Return the decoded query of each GET sent so far."""
        return [
            unquote(urlsplit(request.url).query)
            for request in self.requests
            if request.method == "GET"
        ]


def echoed(request: Any) -> dict[str, Any]:
    """Return the members of a JSON body, or none for a form."""
    try:
        body = request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


@pytest.fixture
def seen() -> Iterator[Seen]:
    """Serve an empty collection, and echo a created object with a key."""
    with requests_mock.Mocker() as mocker:
        mocker.get(requests_mock.ANY, json=[])
        mocker.post(
            requests_mock.ANY,
            json=lambda request, context: {"id": 9, **echoed(request)},
        )
        mocker.patch(requests_mock.ANY, json={})
        yield Seen(mocker)


# The names that are no field's Python name and that the creation reads as the
# key, and those that it sends as extras.
KEY_NAMES = ["pk", "id"]
EXTRA_NAMES = ["_pk", "t__range", "d__range", "a__b", "Tags", "x"]


CREATIONS: dict[str, Callable[[dict[str, Any]], Callable[[], Any]]] = {
    "create": lambda kw: lambda: Keyed.create(**kw),
    "create fields": lambda kw: lambda: Keyed.create(fields=kw),
    "get_or_create defaults": lambda kw: (
        lambda: Keyed.get_or_create(defaults=kw)
    ),
}


@pytest.mark.parametrize("entry", CREATIONS)
@pytest.mark.parametrize("name", KEY_NAMES)
def test_the_key_is_set_by_pk_and_by_its_name(
    seen: Seen, entry: str, name: str
) -> None:
    """``pk`` and the key's field name both send the key."""
    CREATIONS[entry]({name: 7})()
    assert seen.requests[-1].json() == {"id": 7}


@pytest.mark.parametrize("entry", CREATIONS)
@pytest.mark.parametrize("name", EXTRA_NAMES)
def test_any_other_name_is_sent_as_an_extra(
    seen: Seen, entry: str, name: str
) -> None:
    """A name that is no field's Python name and sets no key is not a field."""
    CREATIONS[entry]({name: 7})()
    assert seen.requests[-1].json()[name] == 7


@pytest.mark.parametrize("name", ["pk", "id", "postId", "postId_w"])
@pytest.mark.parametrize(
    "call",
    [
        lambda kw: Posted.create(**kw),
        lambda kw: Posted.create(fields=kw),
        lambda kw: Posted.get_or_create(**kw),
        lambda kw: Posted.get_or_create(defaults=kw),
    ],
    ids=["create", "create fields", "get_or_create", "get_or_create defaults"],
)
def test_the_key_is_set_by_each_of_its_names(
    seen: Seen, call: Callable[[dict[str, Any]], Any], name: str
) -> None:
    """The key's field name, JSON key, write key, and ``pk`` all name it."""
    call({name: 7})
    assert seen.requests[-1].json() == {"postId_w": 7}


@pytest.mark.parametrize("name", ["pk", "id", "postId", "postId_w"])
@pytest.mark.parametrize(
    "call",
    [
        lambda kw: Posted.create(**kw),
        lambda kw: Posted.get_or_create(**kw),
        lambda kw: Posted.get_or_create(defaults=kw),
    ],
    ids=["create", "get_or_create", "get_or_create defaults"],
)
def test_a_key_of_another_type_is_refused_under_each_of_its_names(
    seen: Seen, call: Callable[[dict[str, Any]], Any], name: str
) -> None:
    """The key is built as every key is, whatever name it was given by."""
    with pytest.raises(FieldConversionError, match=r"Posted\.id"):
        call({name: "7"})
    assert seen.requests == []


# A refused collection advises the lookup of several values, which replaces the
# suffix that compares one value and follows a name that has none.
ADVICE = [
    ("t__in", "t__in__in"),
    ("t__in__exact", "t__in__in"),
    ("t__range__gt", "t__range__in"),
    ("a__b__lt", "a__b__in"),
    ("opt__in", "opt__in__in"),
    ("opt__in__exact", "opt__in__in"),
    ("stamp", "stamp__in"),
    ("ownerId", "ownerId__in"),
    ("ownerId__id", "ownerId__id__in"),
    ("ownerId__id__gt", "ownerId__id__in"),
    ("ownerId__pk__lte", "ownerId__pk__in"),
]


@pytest.mark.parametrize(("name", "advice"), ADVICE)
@pytest.mark.parametrize("entry", ["filter", "get", "get_page"])
def test_a_refused_collection_advises_the_lookup_of_several_values(
    seen: Seen, entry: str, name: str, advice: str
) -> None:
    """The advised name is built from the name's resolution."""
    model = Posted if name.startswith("owner") else Keyed
    call = getattr(model, entry)
    with pytest.raises(ValueError, match=rf"such as {advice}$"):
        call(**{name: [3, 4]})
    assert seen.requests == []


@pytest.mark.parametrize("entry", CREATIONS)
def test_the_private_alias_of_the_key_is_no_field(
    seen: Seen, entry: str
) -> None:
    """``_pk`` is sent as it is, so a string is no refused key."""
    CREATIONS[entry]({"_pk": "x"})()
    assert seen.requests[-1].json() == {"_pk": "x"}


def test_the_private_alias_of_the_key_in_a_lookup_and_a_creation(
    seen: Seen,
) -> None:
    """Both the lookup and the creation send ``_pk`` as given."""
    Keyed.get_or_create(_pk=7, id=8)
    assert seen.queries() == ["_pk=7&id=8"]
    assert seen.requests[-1].json() == {"_pk": 7, "id": 8}


def test_the_private_alias_of_the_key_is_no_upload_name(seen: Seen) -> None:
    """An upload named ``_pk`` is sent under that name, not as the key."""
    seen.mocker.post(requests_mock.ANY, json={"id": 1})
    seen.mocker.put(requests_mock.ANY, json={"id": 1})
    seen.mocker.patch(requests_mock.ANY, json={"id": 1})
    Keyed.create(id=1, files={"_pk": b"x"})
    assert b'name="_pk"' in seen.requests[-1].body
    obj = Keyed(json={"id": 1, "title": "a"})
    obj.save(files={"_pk": b"x"})
    assert b'name="_pk"' in seen.requests[-1].body


@pytest.mark.parametrize("name", ["_pk", "pk", "id"])
def test_a_creation_with_files_sends_each_name_by_the_same_rule(
    seen: Seen, name: str
) -> None:
    """The form field of an extra or of the key is named as in a body."""
    seen.mocker.post(requests_mock.ANY, json={"id": 7})
    Keyed.create(fields={name: 7}, files={"f": b"x"})
    sent = "_pk" if name == "_pk" else "id"
    assert f'name="{sent}"'.encode() in seen.requests[-1].body


@pytest.mark.parametrize("name", ["_pk", "pk", "id"])
@pytest.mark.parametrize("entry", ["filter", "get_page"])
def test_a_field_prefetched_is_named_by_its_python_name(
    seen: Seen, entry: str, name: str
) -> None:
    """``_pk`` and the key's other names are no related field."""
    call = getattr(Keyed, entry)
    with pytest.raises(ValueError, match="not a "):
        call(prefetch=[name])
    assert seen.requests == []


def single_pass() -> Iterator[str]:
    """Return a generator of two names."""
    return (item for item in ("a", "b"))


@pytest.mark.parametrize("name", ["t__in", "t__range", "Tags", "_pk", "x"])
@pytest.mark.parametrize(
    "entry",
    [
        "create",
        "get_or_create kwargs",
        "get_or_create params",
        "get_or_create defaults",
    ],
)
def test_a_generator_under_an_extra_is_refused_before_any_request(
    seen: Seen, entry: str, name: str
) -> None:
    """The creation cannot send a generator, whichever way it is given."""
    kw: dict[str, Any] = {"id": 1, name: single_pass()}
    calls: dict[str, Callable[[], Any]] = {
        "create": lambda: Keyed.create(**kw),
        "get_or_create kwargs": lambda: Keyed.get_or_create(**kw),
        "get_or_create params": lambda: Keyed.get_or_create(
            params={"id": 1, name: single_pass()}
        ),
        "get_or_create defaults": lambda: Keyed.get_or_create(
            id=1, defaults={name: single_pass()}
        ),
    }
    with pytest.raises((TypeError, ValueError)):
        calls[entry]()
    assert seen.requests == []
