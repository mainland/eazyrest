"""Multipart creation sends the model's fields and named files together."""

from __future__ import annotations

import email
import email.message
from typing import Any

import pytest
from test_mapped_writes import ModelBase, User

from eazyrest import json_object


@json_object(write_map={"owner": "owner_id"})
class Photo(ModelBase):
    """Model with a file field that the API returns as a URL."""

    class_url = "/photos/"

    id: int
    title: str
    public: bool
    tags: list[str]
    meta: dict[str, int]
    owner: User
    image: str


PHOTO_JSON = {
    "id": 1,
    "title": "t",
    "public": False,
    "tags": [],
    "meta": {},
    "owner": {"id": 2, "name": "Ada"},
    "image": "https://cdn.example.com/1.png",
}


def _form(request: Any) -> dict[str, list[tuple[str | None, bytes]]]:
    """Return the parts of a multipart request, by name.

    Args:
        request: Request that ``requests_mock`` recorded.

    Returns:
        Each part's file name, or ``None``, and content, keyed by name.
    """
    message = email.message_from_bytes(
        b"Content-Type: "
        + request.headers["Content-Type"].encode()
        + b"\r\n\r\n"
        + request.body
    )
    parts: dict[str, list[tuple[str | None, bytes]]] = {}
    payload = message.get_payload()
    assert isinstance(payload, list)
    for part in payload:
        assert isinstance(part, email.message.Message)
        name = str(part.get_param("name", header="content-disposition"))
        content = part.get_payload(decode=True)
        assert isinstance(content, bytes)
        parts.setdefault(name, []).append((part.get_filename(), content))
    return parts


def test_create_uploads_files_with_form_fields(requests_mock: Any) -> None:
    """``create(files=...)`` sends multipart, with fields as form fields."""
    post = requests_mock.post(
        "https://example.com/v1/photos/", json=PHOTO_JSON
    )

    photo = Photo.create(
        title="t",
        public=True,
        tags=["a", "b"],
        owner=User(id=2),
        files={"image": ("a.png", b"PNG")},
    )

    assert post.last_request.headers["Content-Type"].startswith(
        "multipart/form-data"
    )
    assert _form(post.last_request) == {
        "title": [(None, b"t")],
        "public": [(None, b"true")],
        "tags": [(None, b"a"), (None, b"b")],
        "owner_id": [(None, b"2")],
        "image": [("a.png", b"PNG")],
    }
    assert photo.image == "https://cdn.example.com/1.png"


def test_file_aliases_cannot_overwrite_each_other(requests_mock: Any) -> None:
    """File names are checked after write mappings have been applied."""
    with pytest.raises(TypeError, match="owner_id"):
        Photo.create(files={"owner": ("a", b"a"), "owner_id": ("b", b"b")})

    assert not requests_mock.called


@pytest.mark.parametrize("value", [None, [], {}, [[1]], [1, None]])
def test_unrepresentable_form_fields_send_no_request(
    value: Any, requests_mock: Any
) -> None:
    """Multipart has no encoding for a null, mapping, or nested list."""
    with pytest.raises(TypeError, match="form field"):
        Photo.create(extra=value, files={"image": b"x"})
    assert requests_mock.call_count == 0
