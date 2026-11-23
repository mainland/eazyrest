"""A UUID key, and a UUID field, are read from four spellings and no other."""

from __future__ import annotations

import uuid
from typing import Any, Literal
from urllib.parse import unquote, urlsplit

import pytest
import requests_mock

from eazyrest import API, FieldConversionError, JSONObject, json_object

api = API("https://uuid.example/")
TARGET = uuid.UUID("abcdef12-1234-5678-1234-567812345abc")
CANONICAL = str(TARGET)


@json_object
class Doc(JSONObject):
    """A model with a UUID key."""

    class_url = "/docs/"
    id: uuid.UUID


@json_object
class Holder(JSONObject):
    """A model that relates to documents by key."""

    class_url = "/holders/"
    id: int
    doc: Doc | None
    docs: list[Doc]


Doc.register_api(api)
Holder.register_api(api)

ADMITTED = {
    "hyphenated": CANONICAL,
    "hyphenated_upper": CANONICAL.upper(),
    "compact": TARGET.hex,
    "compact_upper": TARGET.hex.upper(),
    "braced": "{" + CANONICAL + "}",
    "braced_upper": "{" + CANONICAL.upper() + "}",
    "urn": "urn:uuid:" + CANONICAL,
    "urn_upper_digits": "urn:uuid:" + CANONICAL.upper(),
}
HEX = TARGET.hex
REFUSED = {
    "hex_prefix": "0x" + HEX[2:],
    "plus_sign": "+" + HEX[1:],
    "minus_sign": "-" + HEX[1:],
    "underscore": HEX[:15] + "_" + HEX[16:],
    "hyphens_elsewhere": "-".join(HEX[i : i + 4] for i in range(0, 32, 4)),
    "leading_space": " " + HEX[1:],
    "trailing_space": HEX[:-1] + " ",
    "trailing_newline": HEX[:-1] + "\n",
    "fullwidth_digit": HEX[:-1] + chr(0xFF17),
    "arabic_indic_digit": HEX[:-1] + chr(0x0667),
    "urn_inside": HEX[:6] + "urn:" + HEX[10:],
    "braced_compact": "{" + HEX + "}",
    "one_brace": "{" + CANONICAL,
    "uppercase_urn_prefix": "URN:UUID:" + CANONICAL,
    "urn_without_hyphens": "urn:uuid:" + HEX,
    "empty": "",
    "hyphenated_then_hyphen": CANONICAL + "-",
    "hyphenated_then_brace": CANONICAL + "}",
    "compact_then_hyphen": HEX + "-",
    "braced_then_brace": "{" + CANONICAL + "}}",
    "urn_then_hyphen": "urn:uuid:" + CANONICAL + "-",
}


@pytest.mark.parametrize("text", ADMITTED.values(), ids=ADMITTED.keys())
def test_a_uuid_key_reads_each_of_four_spellings(text: str) -> None:
    """Every route reads the spelling as the one UUID."""
    assert Doc(id=text).pk == TARGET
    assert Doc(json={"id": text}).pk == TARGET
    assert Doc(json={"id": text}).url == f"/docs/{CANONICAL}/"
    holder = Holder(json={"id": 1, "doc": text, "docs": [text]})
    assert holder.doc is not None
    assert holder.doc.pk == TARGET
    assert [doc.pk for doc in holder.docs] == [TARGET]
    with requests_mock.Mocker() as mocker:
        mocker.get(requests_mock.ANY, json=[])
        list(Doc.filter(id=text))
    assert unquote(urlsplit(mocker.request_history[0].url).query) == (
        f"id={CANONICAL}"
    )


def _refused(call: Any, *named: str) -> None:
    """Assert that a call refuses its value before any request."""
    with requests_mock.Mocker() as mocker:
        mocker.get(requests_mock.ANY, json=[])
        mocker.post(requests_mock.ANY, json={"id": 1})
        with pytest.raises(FieldConversionError) as caught:
            call()
        assert mocker.call_count == 0
    for name in named:
        assert name in str(caught.value)


@pytest.mark.parametrize("text", REFUSED.values(), ids=REFUSED.keys())
def test_a_uuid_key_refuses_every_other_spelling(text: str) -> None:
    """Strings that uuid.UUID reads are refused unless they are one of four."""
    _refused(lambda: Doc(id=text), "Doc.id")
    _refused(lambda: Doc(json={"id": text}), "Doc.id")
    _refused(lambda: list(Doc.filter(id=text)), "Doc.id")
    _refused(lambda: list(Doc.filter(pk__in=[text])), "Doc.id")
    _refused(lambda: Holder.create(doc=text), "Holder.doc")
    _refused(lambda: list(Holder.filter(doc=text)), "Holder.doc")
    holder = Holder(json={"id": 1, "doc": text, "docs": [text]})
    _refused(lambda: holder.doc, "Holder.doc")
    _refused(lambda: holder.docs, "Holder.docs")


@json_object
class Profile(JSONObject):
    """A model with a UUID field that is no key."""

    class_url = "/profiles/"
    id: int
    token: uuid.UUID
    tokens: list[uuid.UUID]


Profile.register_api(api)


@pytest.mark.parametrize("text", ADMITTED.values(), ids=ADMITTED.keys())
def test_a_uuid_field_that_is_no_key_reads_each_of_four_spellings(
    text: str,
) -> None:
    """A field reads the spellings that a key reads, and writes one."""
    profile = Profile(json={"id": 1, "token": text, "tokens": [text]})
    assert profile.token == TARGET
    assert profile.tokens == [TARGET]
    profile.token = TARGET
    assert profile.json["token"] == CANONICAL


@pytest.mark.parametrize("text", REFUSED.values(), ids=REFUSED.keys())
def test_a_uuid_field_that_is_no_key_refuses_every_other_spelling(
    text: str,
) -> None:
    """A date, a time, a decimal, a duration, and a key refuse such text."""
    profile = Profile(json={"id": 1, "token": text, "tokens": [text]})
    with pytest.raises(FieldConversionError, match=r"Profile\.token"):
        profile.token  # noqa: B018
    with pytest.raises(FieldConversionError, match=r"Profile\.tokens"):
        profile.tokens  # noqa: B018


class NilDisplayUUID(uuid.UUID):
    """A UUID that displays as the nil UUID, whatever its value."""

    def __str__(self) -> str:
        """Display the nil UUID."""
        return str(uuid.UUID(int=0))


class TextDisplayUUID(uuid.UUID):
    """A UUID that displays as text that is no UUID."""

    def __str__(self) -> str:
        """Display other text."""
        return "other"


@pytest.mark.parametrize("subclass", [NilDisplayUUID, TextDisplayUUID])
@pytest.mark.parametrize("mode", ["lazy", "eager"])
def test_a_uuid_field_writes_a_subclass_by_its_value(
    subclass: type[uuid.UUID], mode: Literal["lazy", "eager"]
) -> None:
    """A field sends a subclass's UUID, as a key does, not its display text.

    The field holds the nil UUID, so a subclass that displays it would
    otherwise send nothing.
    """
    profile = Profile(
        json={"id": 1, "token": str(uuid.UUID(int=0)), "tokens": []},
        write_mode=mode,
    )
    with requests_mock.Mocker() as mock:
        patch = mock.patch(
            "https://uuid.example/profiles/1/",
            json={"id": 1, "token": CANONICAL, "tokens": []},
        )
        profile.token = subclass(int=TARGET.int)
        profile.save()
    assert patch.call_count == 1
    assert patch.last_request.json() == {"token": CANONICAL}
    assert profile.token == TARGET
