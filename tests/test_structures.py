"""Tests of the refusal of a field type that eazyrest cannot convert."""

from __future__ import annotations

import collections

import pytest

from eazyrest import API, FieldConversionError, JSONObject, json_object

BASE = "https://structures.example.com/"


class StructureBase(JSONObject):
    """Base model of these tests."""


StructureBase.register_api(API(BASE))


def test_a_field_that_cannot_convert_is_refused_naming_the_field() -> None:
    """A ``Counter[str]`` field raises ``TypeError`` when it is decorated.

    The message names the model and the field, and the reason is the cause.
    """
    with pytest.raises(TypeError, match=r"^Tally\.counts: ") as refused:

        @json_object
        class Tally(StructureBase):
            class_url = "/tallies/"

            id: int
            counts: collections.Counter[str]

    assert not isinstance(refused.value, FieldConversionError)
    assert isinstance(refused.value.__cause__, TypeError)
