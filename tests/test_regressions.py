"""Regression tests for model API resolution."""

import pytest

from eazyrest import API, JSONObject, UsageError


def test_api_descriptor_resolves_without_an_owner_class() -> None:
    """The descriptor falls back to the instance's class, or refuses."""

    class Model(JSONObject):
        pass

    Model.register_api(API("https://example.com/"))
    descriptor = vars(JSONObject)["api"]
    obj = Model(json={})

    assert descriptor.__get__(obj, None) is Model.api
    with pytest.raises(UsageError, match="owner class"):
        descriptor.__get__(None, None)
