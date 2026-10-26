"""Tests for the exceptions that eazyrest raises for its own policies."""

from __future__ import annotations

import pickle
from typing import Any

import pytest
import requests

from eazyrest import (
    API,
    APIError,
    DoesNotExist,
    EazyrestError,
    JSONObject,
    UsageError,
    json_object,
)


def test_model_without_api_is_a_usage_error() -> None:
    """Using a model whose class has no registered API raises."""

    @json_object
    class Orphan(JSONObject):
        class_url = "/orphans/"

        id: int

    with pytest.raises(UsageError, match="No API registered"):
        _ = Orphan.api


@pytest.mark.parametrize(
    ("body", "names"),
    [
        ({"email": ["Enter a valid email address: 'x'."]}, "'email'"),
        ({"name": ["Required."], "age": ["Too young."]}, "'age', 'name'"),
        ({"detail": "You do not have permission: 'secret'."}, None),
        ("<html>secret</html>", None),
    ],
)
def test_failed_request_raises_api_error_with_its_body(
    requests_mock: Any, body: Any, names: str | None
) -> None:
    """An error status raises ``APIError``, which holds the parsed body.

    The message names the members of a JSON object body but quotes none of
    its text, which can quote the values that were sent.

    Args:
        body: Error response body, JSON or text.
        names: Member names that the message should list, or ``None``.
    """
    api = API("https://example.com/v1/")
    if isinstance(body, str):
        requests_mock.post(
            "https://example.com/v1/users/", status_code=400, text=body
        )
    else:
        requests_mock.post(
            "https://example.com/v1/users/", status_code=400, json=body
        )

    with pytest.raises(APIError) as info:
        api.post("/users/", json={"email": "x"})

    error = info.value
    assert isinstance(error, requests.HTTPError)
    assert error.response is not None
    assert error.response.status_code == 400
    assert error.data == (None if isinstance(body, str) else body)
    message = str(error)
    assert message.startswith("400 Client Error: None for POST")
    assert "secret" not in message
    assert "'x'" not in message
    if names is None:
        assert "body names" not in message
    else:
        assert message.endswith(f"(body names {names})")


@pytest.mark.parametrize(
    "error",
    [
        DoesNotExist("gone"),
    ],
)
def test_errors_pickle(error: EazyrestError) -> None:
    """An exception reaches another process with its type and message."""
    copy = pickle.loads(pickle.dumps(error))

    assert isinstance(error, EazyrestError)
    assert type(copy) is type(error)
    assert str(copy) == str(error)
    assert vars(copy) == vars(error)


def test_usage_error_keeps_runtime_error() -> None:
    """A handler may catch a usage error through either base."""
    assert issubclass(UsageError, EazyrestError)
    assert issubclass(UsageError, RuntimeError)
