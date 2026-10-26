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
    NotFound,
    UsageError,
    json_object,
)


class ErrorBase(JSONObject):
    """Base class for the models of these tests."""


ErrorBase.register_api(API("https://example.com/v1/"))


@json_object
class Note(ErrorBase):
    """Model whose responses these tests break."""

    class_url = "/notes/"

    id: int
    text: str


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


def test_deleted_object_raises_not_found(requests_mock: Any) -> None:
    """A 404 on a lazy load is ``NotFound``, a ``DoesNotExist``."""
    requests_mock.get(
        "https://example.com/v1/notes/7/",
        status_code=404,
        json={"detail": "Not found."},
    )

    with pytest.raises(DoesNotExist) as info:
        _ = Note(id=7).text

    assert isinstance(info.value, NotFound)
    assert isinstance(info.value, requests.HTTPError)
    assert info.value.data == {"detail": "Not found."}


def test_server_error_is_an_api_error(requests_mock: Any) -> None:
    """A 5xx status raises ``APIError`` but not ``NotFound``."""
    api = API("https://example.com/v1/")
    requests_mock.get("https://example.com/v1/x", status_code=503)

    with pytest.raises(APIError, match=r"^503 Server Error") as info:
        api.get("/x")

    assert not isinstance(info.value, NotFound)
    assert info.value.data is None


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


def _response_with_status(status_code: int) -> requests.Response:
    """Return a response of the given status for a mocked request."""
    response = requests.Response()
    response.status_code = status_code
    response.url = "https://example.com/items/1"
    response.reason = "Reason"
    response.request = requests.Request(
        "GET", "https://example.com/items/1"
    ).prepare()
    return response


@pytest.mark.parametrize(
    ("status_code", "kind"),
    [
        (400, "Client"),
        (499, "Client"),
        (500, "Server"),
        (599, "Server"),
    ],
)
def test_the_edges_of_the_error_statuses_raise_as_client_or_server_errors(
    status_code: int, kind: str
) -> None:
    """Statuses 400 and 499 are client errors, 500 and 599 server errors."""
    api = API("https://example.com/")

    with pytest.raises(APIError, match=rf"^{status_code} {kind} Error"):
        api.raise_for_response(_response_with_status(status_code))


@pytest.mark.parametrize("status_code", [399, 600])
def test_the_statuses_beside_the_error_range_do_not_raise(
    status_code: int,
) -> None:
    """A status below 400 or above 599 is not a failure."""
    api = API("https://example.com/")

    api.raise_for_response(_response_with_status(status_code))
