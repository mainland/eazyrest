"""When and with what error each refusal that the guide states is raised."""

from __future__ import annotations

import pytest
import requests_mock

from eazyrest import API, JSONObject, ResponseShapeError, json_object

api = API("https://timing.example/")


@json_object
class Machine(JSONObject):
    """A model whose summaries lack a field."""

    class_url = "/machines/"
    id: int
    name: str
    note: str


Machine.register_api(api)


def test_assigning_a_field_that_the_json_lacks_raises_attribute_error() -> (
    None
):
    """A lazy object loads before it raises, one built from JSON does not."""
    summary = Machine(json={"id": 1, "name": "a"})
    with pytest.raises(AttributeError, match="note"):
        summary.note = "x"
    lazy = Machine(id=2)
    with requests_mock.Mocker() as mocker:
        mocker.get(
            "https://timing.example/machines/2/", json={"id": 2, "name": "b"}
        )
        with pytest.raises(AttributeError, match="note"):
            lazy.note = "x"
        assert mocker.call_count == 1


def test_the_api_sends_no_head_request() -> None:
    """There is no method for one, so the redirect policy names only a GET."""
    assert not hasattr(API, "head")
    assert not hasattr(API, "request")


def test_a_response_shape_error_may_have_no_response() -> None:
    """An error from decoded JSON in a hook holds none."""
    assert ResponseShapeError("not one object").response is None
