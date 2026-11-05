"""Write-only fields in declarations, model state, and HTTP writes."""

from __future__ import annotations

import pytest

from eazyrest import API, JSONObject, json_object


class ModelBase(JSONObject):
    """Models served by the test API."""


ModelBase.register_api(API("https://example.com/v1/"))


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
