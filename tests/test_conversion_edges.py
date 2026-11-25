"""Edges of conversion that the other tests leave out."""

from __future__ import annotations

import enum
from typing import Any

import pytest

from eazyrest import FieldConversionError, JSONObject, json_object


class Strict(enum.Enum):
    """An enum whose ``_missing_()`` has a message of its own."""

    A = "a"

    @classmethod
    def _missing_(cls, value: object) -> Any:
        raise ValueError("no such status in the catalog")


def test_an_enums_own_value_error_keeps_its_message() -> None:
    """Only the message that Python writes, which quotes the value, goes."""

    @json_object
    class Holder(JSONObject):
        """A model with a field of the enum."""

        class_url = "/holders/"
        id: int
        value: Strict

    with pytest.raises(FieldConversionError) as caught:
        _ = Holder(json={"id": 1, "value": "zzz"}).value
    assert str(caught.value).endswith("no such status in the catalog")
    assert "zzz" not in str(caught.value)
