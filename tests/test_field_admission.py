"""Check a field declaration against the model's available conversions."""

from __future__ import annotations

import ipaddress
from typing import Any

from eazyrest import JSONObject, json_object


def test_raw_json_of_any_is_kept_as_it_is() -> None:
    """A field annotated Any reads the supplied JSON."""

    @json_object
    class Holder(JSONObject):
        value: Any

    assert Holder(json={"value": [1, {"a": None}]}).value == [1, {"a": None}]


def test_an_inherited_field_can_be_converted_by_model_hooks() -> None:
    """A subclass may supply the conversions for its base class's field."""

    @json_object
    class Record(JSONObject):
        id: int
        address: ipaddress.IPv4Address

    class Endpoint(Record):
        def from_json(self, value: Any, ty: type[Any]) -> Any:
            if ty is ipaddress.IPv4Address:
                return ipaddress.IPv4Address(value)
            return super().from_json(value, ty)

        def to_json(self, value: Any, ty: type[Any]) -> Any:
            if ty is ipaddress.IPv4Address:
                return str(value)
            return super().to_json(value, ty)

    endpoint = Endpoint(json={"id": 1, "address": "192.0.2.1"})
    assert endpoint.address == ipaddress.IPv4Address("192.0.2.1")
    endpoint.address = ipaddress.IPv4Address("192.0.2.2")
    assert endpoint.json["address"] == "192.0.2.2"
