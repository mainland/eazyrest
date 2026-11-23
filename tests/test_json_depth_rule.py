"""A response is bounded by the default depth, and a count stops at a limit."""

from __future__ import annotations

from typing import Any

import pytest
import requests_mock

from eazyrest import API, JSONObject, LimitExceeded, json_object
from eazyrest._errors import _json_depth

BASE = "https://json-depth-rule.example/"
api = API(BASE)


@json_object
class Holder(JSONObject):
    """A model with a field that keeps its JSON as it is."""

    class_url = "/holders/"
    id: int
    value: Any


Holder.register_api(api)


def nested(depth: int, kind: str = "list") -> Any:
    """Return a value of the given depth, a flat list having depth 1."""
    value: Any = 0
    for level in range(depth):
        if kind == "list" or (kind == "mixed" and level % 2):
            value = [value]
        else:
            value = {"k": value}
    return value


@pytest.mark.parametrize("kind", ["list", "dict", "mixed"])
@pytest.mark.parametrize("depth", [0, 1, 2, 126, 127, 128, 129, 400])
def test_the_count_is_the_depth_and_a_limit_stops_it(
    depth: int, kind: str
) -> None:
    """A limit reports no more than one level past itself."""
    assert _json_depth(nested(depth, kind)) == depth
    for limit in (0, 1, 127, 128):
        assert _json_depth(nested(depth, kind), limit) == min(depth, limit + 1)


@pytest.mark.parametrize(
    ("depth", "accepted"),
    [(127, True), (128, True), (129, False), (130, False)],
)
def test_a_response_is_bounded_by_the_default_depth(
    depth: int, accepted: bool
) -> None:
    """A response of 128 levels is read and one of 129 is not."""
    with requests_mock.Mocker() as mocker:
        mocker.get(
            BASE + "holders/",
            json=[{"id": 1, "value": nested(depth - 2)}],
        )
        if accepted:
            assert Holder.get(id=1).value == nested(depth - 2)
        else:
            with pytest.raises(LimitExceeded, match="max_json_depth"):
                Holder.get(id=1)
