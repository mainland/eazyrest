"""One rule says which value is a collection of items, at every entry point.

A collection of items is iterable and is not a string, a bytes-like value, or a
mapping of any kind. A read, an assignment, and a prefetch agree on which value
that is.
"""

from __future__ import annotations

from typing import Any

import pytest
import requests_mock

from eazyrest import API, FieldConversionError, JSONObject, json_object

FETCHED: list[Any] = []
BASE = "https://collection-rule.example/"
api = API(BASE)


@json_object
class Owner(JSONObject):
    """A related model."""

    class_url = "/owners/"
    id: int

    @classmethod
    def bulk_get_by_pks(  # type: ignore[no-untyped-def]
        cls, pks, *, api, **kwargs
    ):
        """Record the keys that were asked for, and give each an object."""
        FETCHED.extend(pks)
        return {pk: cls(json={"id": pk}, api=api) for pk in pks}


@json_object
class Thing(JSONObject):
    """A model with a collection of values and one of related objects."""

    class_url = "/things/"
    id: int
    tags: list[str]
    flags: set[str]
    owners: list[Owner]


Owner.register_api(api)
Thing.register_api(api)

START = {"id": 1, "tags": [], "flags": [], "owners": []}


def _id(item: Any) -> str:
    return getattr(item, "__name__", type(item).__name__)


@pytest.mark.parametrize("value", ["ab", b"ab".decode(), {"7": "x"}], ids=_id)
def test_a_prefetch_reads_no_keys_from_a_value_that_is_no_collection(
    value: Any,
) -> None:
    """A string or object where a collection belongs fetches no keys."""
    FETCHED.clear()
    with requests_mock.Mocker() as mocker:
        mocker.get(BASE + "things/", json=[{**START, "owners": value}])
        list(Thing.filter(prefetch=["owners"]))
        assert FETCHED == []


def test_a_collection_keyed_by_related_objects_is_no_related_collection() -> (
    None
):
    """A mapping whose keys are related objects is not a collection of them."""
    obj = Thing(json=dict(START), write_mode="lazy")
    with pytest.raises(FieldConversionError):
        obj.owners = {Owner(json={"id": 1}): 1}  # type: ignore[assignment]
