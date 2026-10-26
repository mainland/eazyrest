"""Exceptions that eazyrest raises for its own policies."""

from __future__ import annotations

import requests


class EazyrestError(Exception):
    """Base class of the exceptions that eazyrest defines.

    Each subclass that replaces an exception of another type, such as
    ``requests.HTTPError`` or ``ValueError``, also derives from that type, so
    code that catches the other type still catches it.
    """


class DoesNotExist(EazyrestError):
    """Raised when no object matches a query that expects one result."""


class MultipleObjectsReturned(EazyrestError):
    """Raised when a query expected one object but got multiple results."""


class PrefetchNotSupported(EazyrestError):
    """Raised when a related model does not support bulk lookup."""


class APIError(EazyrestError, requests.HTTPError):
    """Raised for a response whose status reports a failed request.

    ``API.raise_for_response()`` raises it, or ``NotFound`` for a 404, in
    place of requests' ``HTTPError``, which it also is. The ``response``
    attribute holds the response.

    The message names the method and status, and the members of a JSON
    object body other than ``detail``, such as the fields that a Django REST
    Framework validation error names. It does not quote the body, whose
    messages can quote the values that were sent. The parsed body is in
    ``data``.
    """

    response: requests.Response
    """The response whose status reports the failure, which an ``APIError``
    always has, although requests types ``HTTPError.response`` as optional."""

    data: object
    """The response's JSON body, or ``None`` if the body is not JSON."""

    def __init__(
        self, message: str, *, response: requests.Response, data: object
    ) -> None:
        """Describe a failed request.

        Args:
            message: Description of the failure.
            response: Response whose status reports the failure.
            data: The response's JSON body, or ``None``.
        """
        super().__init__(message, response=response)
        self.data = data


class NotFound(APIError, DoesNotExist):
    """Raised for a response with status 404.

    It is also ``DoesNotExist``, so ``except DoesNotExist`` catches an object
    that a lazy load finds deleted, as it catches a lookup that matches
    nothing.
    """


class RedirectError(EazyrestError, requests.HTTPError):
    """A write returned a 3xx response, available as ``response``."""


class UsageError(EazyrestError, RuntimeError):
    """Raised when eazyrest is used in a way it does not support."""


def _is_failure(status_code: int) -> bool:
    """Return whether a status reports a failed request.

    A 4xx or 5xx status does, as for ``requests.Response.ok``.

    Args:
        status_code: HTTP status code.

    Returns:
        Whether the status is a client or server error.
    """
    return 400 <= status_code < 600


def _response_method(resp: requests.Response) -> str:
    """Return the request method when the response identifies it."""
    method: object = getattr(resp.request, "method", None)
    return method if isinstance(method, str) else "HTTP request"


def _api_error(resp: requests.Response) -> APIError:
    """Return the exception for a response whose status reports a failure.

    Args:
        resp: Failed response.

    Returns:
        ``NotFound`` for a 404 and ``APIError`` otherwise, with the body's
        JSON, if any, as ``data``. The message holds the status, the reason
        phrase, and the request.
    """
    data: object = None
    if resp.content:
        try:
            data = resp.json()
        except ValueError:
            data = None

    kind = "Client" if 400 <= resp.status_code < 500 else "Server"
    reason = str(resp.reason)
    message = (
        f"{resp.status_code} {kind} Error: {reason} for "
        f"{_response_method(resp)}"
    )
    if isinstance(data, dict):
        names = sorted(str(name) for name in data if name != "detail")
        shown = [repr(name) for name in names]
        if shown:
            message += f" (body names {', '.join(shown)})"
    error_type = NotFound if resp.status_code == 404 else APIError
    return error_type(message, response=resp, data=data)
