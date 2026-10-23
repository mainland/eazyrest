"""Ordinary UUID fields read four text spellings and write hyphenated text."""

from __future__ import annotations

import uuid
from typing import Any, Literal

import pytest

from eazyrest import API, FieldConversionError, JSONObject, json_object

api = API("https://uuid.example/")
TARGET = uuid.UUID("abcdef12-1234-5678-1234-567812345abc")
CANONICAL = str(TARGET)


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
    """A scalar and a collection read the same four UUID spellings."""
    profile = Profile(json={"id": 1, "token": text, "tokens": [text]})
    assert profile.token == TARGET
    assert profile.tokens == [TARGET]
    profile.token = TARGET
    assert profile.json["token"] == CANONICAL


@pytest.mark.parametrize("text", REFUSED.values(), ids=REFUSED.keys())
def test_a_uuid_field_that_is_no_key_refuses_every_other_spelling(
    text: str,
) -> None:
    """Malformed text names the field that could not be read."""
    profile = Profile(json={"id": 1, "token": text, "tokens": [text]})
    with pytest.raises(FieldConversionError, match=r"Profile\.token"):
        profile.token  # noqa: B018
    with pytest.raises(FieldConversionError, match=r"Profile\.tokens"):
        profile.tokens  # noqa: B018


@pytest.mark.parametrize("value", [5, {}, []])
def test_a_uuid_field_requires_text(value: Any) -> None:
    """A value of the wrong type raises a field error with its cause."""
    profile = Profile(json={"id": 1, "token": value})
    with pytest.raises(FieldConversionError, match=r"Profile\.token") as info:
        _ = profile.token
    assert isinstance(info.value.__cause__, TypeError)


def test_a_uuid_assignment_writes_hyphenated_text(requests_mock: Any) -> None:
    """A UUID and a list of UUIDs use the same spelling in the PATCH."""
    saved = {"id": 1, "token": CANONICAL, "tokens": [CANONICAL]}
    patch = requests_mock.patch("https://uuid.example/profiles/1/", json=saved)
    profile = Profile(
        json={"id": 1, "token": str(uuid.UUID(int=0)), "tokens": []}
    )
    profile.token = TARGET
    profile.tokens = [TARGET]
    profile.save()
    assert patch.last_request.json() == {
        "token": CANONICAL,
        "tokens": [CANONICAL],
    }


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
    subclass: type[uuid.UUID],
    mode: Literal["lazy", "eager"],
    requests_mock: Any,
) -> None:
    """A field sends a subclass's UUID, not its display text.

    The field holds the nil UUID, so a subclass that displays it would
    otherwise send nothing.
    """
    profile = Profile(
        json={"id": 1, "token": str(uuid.UUID(int=0)), "tokens": []},
        write_mode=mode,
    )
    patch = requests_mock.patch(
        "https://uuid.example/profiles/1/",
        json={"id": 1, "token": CANONICAL, "tokens": []},
    )
    profile.token = subclass(int=TARGET.int)
    profile.save()
    assert patch.call_count == 1
    assert patch.last_request.json() == {"token": CANONICAL}
    assert profile.token == TARGET
