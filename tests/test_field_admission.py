"""Check a field declaration against the model's available conversions."""

from __future__ import annotations

from typing import Any

from eazyrest import JSONObject, json_object


def test_raw_json_of_any_is_kept_as_it_is() -> None:
    """A field annotated Any reads the supplied JSON."""

    @json_object
    class Holder(JSONObject):
        value: Any

    assert Holder(json={"value": [1, {"a": None}]}).value == [1, {"a": None}]
