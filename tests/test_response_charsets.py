"""A JSON body is decoded as UTF-8 whatever charset it declares."""

from __future__ import annotations

import codecs
import encodings
import pkgutil
from collections.abc import Callable
from typing import Any

import pytest
import requests
import requests_mock

from eazyrest import API, APIError, JSONObject, ResponseShapeError, json_object
from eazyrest._errors import _body_text

BASE = "https://charsets.example/"
api = API(BASE)


@json_object
class City(JSONObject):
    """A model that the tests load, list, and create."""

    class_url = "/cities/"
    id: int
    name: str


City.register_api(api)

TEXT = '{"id": 1, "name": "Zürich"}'
UTF_8 = TEXT.encode()


def _codec_names() -> list[str]:
    """Return every codec name and alias that ``encodings`` registers."""
    names = {
        info.name
        for info in pkgutil.iter_modules(encodings.__path__)
        if not info.name.startswith("_") and info.name not in {"aliases"}
    }
    names |= set(encodings.aliases.aliases)
    names.add("undefined")
    names.add("punycode")
    return sorted(names)


OTHER_NAMES = _codec_names()


def _serve(
    mocker: Any, body: bytes, content_type: str | None, status: int = 200
) -> None:
    """Answer every request with ``body``, and the status for ``/broken/``."""
    headers = {} if content_type is None else {"Content-Type": content_type}
    mocker.register_uri(
        requests_mock.ANY,
        requests_mock.ANY,
        content=body,
        headers=headers,
    )
    mocker.register_uri(
        requests_mock.ANY,
        BASE + "broken/",
        content=body,
        headers=headers,
        status_code=500,
    )


def _failed_status() -> object:
    """Return the JSON that the error of a failed status holds."""
    try:
        api.get("/broken/")
    except APIError as err:
        return err.data["name"] if isinstance(err.data, dict) else None
    raise AssertionError("The failed status raised nothing")


LISTING = f"[{TEXT}]"
# Each entry point, with the JSON that it reads and what it returns.
ENTRY_POINTS: dict[str, tuple[str, Callable[[], object]]] = {
    "load": (TEXT, lambda: City(id=1).name),
    "filter": (LISTING, lambda: next(iter(City.filter())).name),
    "write": (TEXT, lambda: City.create(name="x").name),
    "failed status": (TEXT, _failed_status),
}


@pytest.mark.parametrize("name", OTHER_NAMES)
def test_a_charset_that_is_not_listed_reads_the_body_as_utf_8(
    name: str,
) -> None:
    """The name is ignored, whatever codec it names."""
    resp = requests.Response()
    resp._content = UTF_8
    resp.headers["Content-Type"] = f"application/json; charset={name}"

    assert _body_text(resp) == TEXT


@pytest.mark.parametrize(
    ("text", "read"), ENTRY_POINTS.values(), ids=ENTRY_POINTS.keys()
)
@pytest.mark.parametrize(
    "content_type",
    [
        "application/json; charset=zip",
        "application/json; charset=punycode",
        "application/json; charset=undefined",
        "application/json; charset=utf8",
        "application/json; charset=us-ascii",
        "application/json; charset=",
        "application/json",
        "text/plain",
        None,
    ],
)
def test_a_body_with_any_other_charset_is_read_as_utf_8_at_every_entry_point(
    text: str, read: Callable[[], object], content_type: str | None
) -> None:
    """Each entry point reads the name that the body holds."""
    with requests_mock.Mocker() as mocker:
        _serve(mocker, text.encode(), content_type)
        assert read() == "Zürich"


def test_a_byte_order_mark_is_dropped_from_a_body_that_is_utf_8() -> None:
    """A body that declares UTF-8, or nothing, may begin with the mark."""
    for content_type in ("application/json; charset=utf-8", "text/plain"):
        resp = requests.Response()
        resp._content = b"\xef\xbb\xbf" + UTF_8
        resp.headers["Content-Type"] = content_type
        assert _body_text(resp) == TEXT


@pytest.mark.parametrize(
    ("text", "read"), ENTRY_POINTS.values(), ids=ENTRY_POINTS.keys()
)
def test_a_latin_1_body_declared_iso_8859_1_is_not_json(
    text: str, read: Callable[[], object]
) -> None:
    """The declared name is not honored, so the bytes are not UTF-8."""
    body = text.encode("latin-1")
    with requests_mock.Mocker() as mocker:
        _serve(mocker, body, "application/json; charset=ISO-8859-1")
        if read is _failed_status:
            assert read() is None
        else:
            with pytest.raises(ResponseShapeError, match="does not hold JSON"):
                read()


def test_a_declared_name_never_reaches_the_codec_registry() -> None:
    """A search function never sees the name of a charset that is read."""
    seen: list[str] = []

    def search(name: str) -> None:
        seen.append(name)

    codecs.register(search)
    try:
        resp = requests.Response()
        resp._content = UTF_8
        resp.headers["Content-Type"] = (
            "application/json; charset=never-registered-before-1234"
        )
        assert _body_text(resp) == TEXT
    finally:
        codecs.unregister(search)

    assert not any("never-registered" in name for name in seen)
