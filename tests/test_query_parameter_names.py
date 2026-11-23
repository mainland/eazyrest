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


CREATIONS: dict[str, Callable[[dict[str, Any]], Callable[[], Any]]] = {
    "create": lambda kw: lambda: Keyed.create(**kw),
    "create fields": lambda kw: lambda: Keyed.create(fields=kw),
    "get_or_create defaults": lambda kw: (
        lambda: Keyed.get_or_create(defaults=kw)
    ),
}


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
@pytest.mark.parametrize("entry", ["filter", "get_page"])
def test_a_field_prefetched_is_named_by_its_python_name(
    seen: Seen, entry: str, name: str
) -> None:
    """``_pk`` and the key's other names are no related field."""
    call = getattr(Keyed, entry)
    with pytest.raises(ValueError, match="not a "):
        call(prefetch=[name])
    assert seen.requests == []
