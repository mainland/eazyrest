"""Write-only fields in declarations, model state, and HTTP writes."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import API, JSONObject, WriteMode, json_object


class ModelBase(JSONObject):
    """Models served by the test API."""


ModelBase.register_api(API("https://example.com/v1/"))


@json_object(write_only={"password"})
class Login(ModelBase):
    """Model with a field that the API accepts but never returns."""

    class_url = "/logins/"

    id: int
    name: str
    password: str


LOGIN_JSON = {"id": 1, "name": "ada"}


def test_write_only_field_is_sent_by_create_but_not_kept(
    requests_mock: Any,
) -> None:
    """``create()`` sends a write-only field, and the object drops it."""
    post = requests_mock.post(
        "https://example.com/v1/logins/", json=LOGIN_JSON
    )

    login = Login.create(name="ada", password="hunter2")

    assert post.last_request.json() == {"name": "ada", "password": "hunter2"}
    assert login.json == LOGIN_JSON
    with pytest.raises(AttributeError, match="write-only"):
        _ = login.password


@pytest.mark.parametrize("loaded", [True, False])
@pytest.mark.parametrize("write_mode", ["lazy", "eager"])
def test_write_only_field_is_assigned_and_sent(
    requests_mock: Any, write_mode: WriteMode, loaded: bool
) -> None:
    """Assigning a write-only field sends it without keeping or loading it.

    Args:
        write_mode: Write mode of the login.
        loaded: Whether the login was loaded before the assignment.
    """
    get = requests_mock.get(
        "https://example.com/v1/logins/1/", json=LOGIN_JSON
    )
    patch = requests_mock.patch(
        "https://example.com/v1/logins/1/", json=LOGIN_JSON
    )
    if loaded:
        login = Login(json=LOGIN_JSON, write_mode=write_mode)
    else:
        login = Login(id=1, write_mode=write_mode)

    login.password = "hunter2"
    login.save()

    assert patch.last_request.json() == {"password": "hunter2"}
    assert not get.called
    assert "password" not in (login._json or {})
    assert login._pending_updates == {}
    assert login.name == "ada"
    assert "password" not in login.json


@pytest.mark.parametrize(
    "body", [{"password": "hunter2"}, {"detail": "ok"}, {"name": "ada"}]
)
def test_write_only_save_keeps_the_key_of_an_unloaded_object(
    requests_mock: Any, body: dict[str, Any]
) -> None:
    """A write-only save whose body lacks the key can still load the object.

    The body becomes the object's partial JSON, which keeps the key that the
    object was saved under, so a read of another field loads from its URL.

    Args:
        body: Response body of the write, without the primary key.
    """
    get = requests_mock.get(
        "https://example.com/v1/logins/1/", json=LOGIN_JSON
    )
    requests_mock.patch("https://example.com/v1/logins/1/", json=body)
    login = Login(id=1)

    login.password = "hunter2"
    login.save()

    assert login.id == 1
    assert login.name == "ada"
    assert get.call_count == (0 if "name" in body else 1)
    assert "password" not in login.json


def test_pending_write_only_field_is_not_kept_by_a_load(
    requests_mock: Any,
) -> None:
    """A load before ``save()`` does not put the pending value in the JSON."""
    requests_mock.get("https://example.com/v1/logins/1/", json=LOGIN_JSON)
    login = Login(id=1)

    login.password = "hunter2"

    assert login.name == "ada"
    assert login.json == LOGIN_JSON
    assert login._pending_updates == {"password": "hunter2"}


def test_json_holds_no_pending_write_only_field(requests_mock: Any) -> None:
    """A write-only value that is pending is not in ``json``."""
    requests_mock.get("https://example.com/v1/logins/1/", json=LOGIN_JSON)
    login = Login(id=1)

    login.password = "hunter2"
    login.name = "grace"

    assert "password" not in login.json
    assert login.json == {**LOGIN_JSON, "name": "grace"}
    assert login._pending_updates == {"password": "hunter2", "name": "grace"}


@pytest.mark.parametrize(
    ("options", "match"),
    [
        ({"write_only": {"nope"}}, "names \\['nope'\\]"),
        ({"write_only": {"id"}}, "primary key"),
    ],
)
def test_write_only_must_name_a_readable_field(
    options: dict[str, Any], match: str
) -> None:
    """``write_only`` must name fields of the class, and not its key.

    Args:
        options: Options for ``json_object()``.
        match: Pattern that the ``ValueError`` message should match.
    """
    with pytest.raises(ValueError, match=match):

        @json_object(**options)
        class Broken(ModelBase):
            id: int
            name: str


@pytest.mark.parametrize(
    "source", ["constructor", "push", "load", "create", "save"]
)
def test_write_only_values_never_enter_json(
    requests_mock: Any, source: str
) -> None:
    """Both response and caller JSON exclude declared write-only values.

    Args:
        source: Source of JSON containing a write-only member.
    """
    payload = {**LOGIN_JSON, "password": "dummy"}
    if source == "constructor":
        doc = Login(json=payload)
    elif source == "create":
        requests_mock.post("https://example.com/v1/logins/", json=payload)
        doc = Login.create(name="ada", password="dummy")
    elif source == "load":
        requests_mock.get("https://example.com/v1/logins/1/", json=payload)
        doc = Login(id=1)
    else:
        doc = Login(json=LOGIN_JSON)
        if source == "push":
            doc.update_from_json(payload)
        else:
            requests_mock.patch(
                "https://example.com/v1/logins/1/", json=payload
            )
            doc.name = "new"
            doc.save()

    assert "password" not in doc.json
    assert "password" in payload


def test_write_only_save_with_empty_body_leaves_object_unloaded(
    requests_mock: Any,
) -> None:
    """Saving only a secret needs no load, and a later read loads."""
    patch = requests_mock.patch(
        "https://example.com/v1/logins/1/", status_code=204
    )
    detail = requests_mock.get(
        "https://example.com/v1/logins/1/", json=LOGIN_JSON
    )
    doc = Login(id=1)
    doc.password = "dummy"

    doc.save()

    assert patch.last_request.json() == {"password": "dummy"}
    assert not detail.called
    assert doc.name == "ada"
    assert detail.call_count == 1
    assert "password" not in doc.json


@pytest.mark.parametrize("loaded", [False, True])
@pytest.mark.parametrize("named", [False, True])
def test_update_from_json_discards_only_named_write_only_changes(
    requests_mock: Any, loaded: bool, named: bool
) -> None:
    """An authoritative field name clears its queued write and stays hidden."""
    doc = Login(json=LOGIN_JSON) if loaded else Login(id=1)
    doc.password = "dummy-local"
    patch = requests_mock.patch(
        "https://example.com/v1/logins/1/", status_code=204
    )
    payload = {"name": "server"}
    if named:
        payload["password"] = "dummy-server"

    doc.update_from_json(payload)
    doc.save()

    assert doc.name == "server"
    assert "password" not in doc.json
    if named:
        assert requests_mock.call_count == 0
    else:
        assert requests_mock.call_count == 1
        assert patch.last_request.json() == {"password": "dummy-local"}


def test_redeclaring_a_hidden_field_preserves_its_key_and_policy() -> None:
    """An omitted setting preserves an inherited write-only descriptor."""

    @json_object(write_only={"value"}, field_map={"value": "token"})
    class Account(ModelBase):
        id: int
        value: str

    @json_object
    class Child(Account):
        value: str

    obj = Child(json={"id": 1, "token": "initial"})
    obj.value = "updated"
    assert obj.json == {"id": 1}
    assert obj._pending_updates == {"token": "updated"}
    with pytest.raises(AttributeError, match="write-only"):
        _ = obj.value
