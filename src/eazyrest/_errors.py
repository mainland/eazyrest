"""Exceptions that eazyrest raises for its own policies."""

from __future__ import annotations

import json
from typing import Any

import requests


class EazyrestError(Exception):
    """Base class of the exceptions that eazyrest defines.

    Each subclass that replaces an exception of another type, such as
    ``requests.HTTPError`` or ``ValueError``, also derives from that type, so
    code that catches the other type still catches it.

    Every subclass pickles, with its attributes, so that an error raised in
    another process, as by a ``concurrent.futures.ProcessPoolExecutor``,
    reaches the caller with its type. There are two exceptions. An error that
    holds the request of a raw ``API`` request whose body is a stream, such as
    an open file, does not pickle, because the request keeps the stream and a
    stream does not pickle. Model writes encode their bodies to bytes, so their
    errors pickle. A ``FieldConversionError`` whose model pickle cannot find by
    its module and name, as a model that a function defines, does not pickle
    either.
    """

    def __reduce__(self) -> tuple[Any, ...]:
        """Return how to rebuild this exception without its constructor.

        A subclass's constructor may take other arguments than ``args``.

        Returns:
            A function that rebuilds the exception from its type, ``args``, and
            attributes, and those three.
        """
        return (_rebuild, (type(self), self.args, dict(vars(self))))


def _rebuild(
    cls: type[EazyrestError], args: tuple[Any, ...], state: dict[str, Any]
) -> EazyrestError:
    """Rebuild a pickled eazyrest exception.

    Args:
        cls: The exception's type.
        args: Its ``args``.
        state: Its attributes.

    Returns:
        The exception.
    """
    error = cls.__new__(cls)
    Exception.__init__(error, *args)
    vars(error).update(state)
    return error


class DoesNotExist(EazyrestError):
    """Raised when no object matches a query that expects one result."""


class MultipleObjectsReturned(EazyrestError):
    """Raised when a query expected one object but got multiple results."""


class PrefetchNotSupported(EazyrestError):
    """Raised when explicit prefetch is requested for an unsupported model."""


class APIError(EazyrestError, requests.HTTPError):
    """Raised for a response whose status reports a failed request.

    ``API.raise_for_response()`` raises it, or ``NotFound`` for a 404, in
    place of requests' ``HTTPError``, which it also is. The ``response``
    attribute holds the response.

    The message names the method and status. For a JSON object body, it lists
    the first ten member names in sorted order, excluding ``detail``, and
    reports the number of any remaining names. Each name is cut to 40
    characters. The complete parsed body is in ``data``.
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
    """Raised for an unsafe redirect or an unconfirmed model write.

    A redirect is refused if it leads to an origin that the API does not
    allow, or if requests would follow it without the request's body or with
    another method. The ``response`` attribute holds the redirect.
    """


class PaginationError(EazyrestError, ValueError):
    """Raised when following a collection's pages is refused.

    A next-page link or a redirect from a page request may lead to another
    origin, or name a page already read, which would never end.
    """


class ResponseShapeError(EazyrestError, TypeError, ValueError):
    """Raised when a response's JSON does not have the expected shape.

    For example, an object's response holds a list, or a collection page has
    no list of results.
    """

    response: requests.Response | None
    """The response whose JSON is refused. It may be ``None``, as when the
    error is raised from decoded JSON in a hook such as ``object_json()``, so
    test it before use."""

    def __init__(
        self, *args: object, response: requests.Response | None = None
    ) -> None:
        """Describe a response that is refused.

        Args:
            *args: The message, as ``Exception`` takes it.
            response: The response whose JSON is refused, if one is in scope.
        """
        super().__init__(*args)
        self.response = response


class UsageError(EazyrestError, RuntimeError):
    """Raised when eazyrest is used in a way it does not support.

    For example, a model has no registered API, or a lazy related collection
    is iterated a second time.
    """


def _response_json(resp: requests.Response) -> object:
    """Return the JSON that a response's body holds."""
    try:
        return json.loads(_body_text(resp))
    except ValueError:
        pass
    raise ResponseShapeError(
        f"The response to {_response_method(resp)}, with status "
        f"{resp.status_code}, does not hold JSON",
        response=resp,
    )


def _body_text(resp: requests.Response) -> str:
    """Decode a response's body strictly, as JSON is exchanged.

    JSON that systems exchange is UTF-8, by RFC 8259, section 8.1, and a body
    that is not valid in its charset must not read as other text, which
    ``requests`` would do by replacing each bad byte with U+FFFD, or by
    guessing the charset of a body that declares none. The body is decoded as
    UTF-8 whatever charset it declares, so no name that a server sends reaches
    the codec registry.

    Args:
        resp: requests.Response whose body is decoded.

    Returns:
        The body as text. An initial byte order mark is dropped from a body
        that is UTF-8.

    Raises:
        ValueError: If the body does not decode in UTF-8.
    """
    charset = "utf-8-sig"
    try:
        return resp.content.decode(charset)
    except UnicodeError as err:
        raise ValueError("The body is not valid text") from err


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


def _printable(text: object) -> str:
    """Return text that a server chose, with its control characters escaped.

    Args:
        text: Text, such as a reason phrase.

    Returns:
        The text, with each character that is not printable escaped as
        ``repr()`` escapes it.
    """
    return "".join(
        char if char.isprintable() else repr(char)[1:-1] for char in str(text)
    )


_SHOWN_LENGTH = 40
"""The most characters of a reason phrase or a body's name that a message
shows, for text that a server chose."""


def _api_error(resp: requests.Response) -> APIError:
    """Return the exception for a response whose status reports a failure.

    Args:
        resp: Failed response.

    Returns:
        ``NotFound`` for a 404 and ``APIError`` otherwise, with the body's
        JSON, if any, as ``data``. The message holds the status, the reason
        phrase cut to 40 characters, and the request.
    """
    data: object = None
    if resp.content:
        try:
            data = _response_json(resp)
        except ResponseShapeError:
            data = None

    kind = "Client" if 400 <= resp.status_code < 500 else "Server"
    # The reason phrase is chosen by the server, as the body's names are, and a
    # status line can be 65,536 bytes long, so it is bounded too.
    reason = str(resp.reason)
    if len(reason) > _SHOWN_LENGTH:
        reason = reason[:_SHOWN_LENGTH] + "..."
    message = (
        f"{resp.status_code} {kind} Error: {_printable(reason)} for "
        f"{_response_method(resp)}"
    )
    if isinstance(data, dict):
        # A server chooses the names, so bound them, and quote them, so that
        # a newline or an escape sequence reaches a log as text.
        names = sorted(str(name) for name in data if name != "detail")
        shown = [
            repr(
                name
                if len(name) <= _SHOWN_LENGTH
                else name[:_SHOWN_LENGTH] + "..."
            )
            for name in names[:10]
        ]
        if len(names) > 10:
            shown.append(f"and {len(names) - 10} more")
        if shown:
            message += f" (body names {', '.join(shown)})"
    error_type = NotFound if resp.status_code == 404 else APIError
    return error_type(message, response=resp, data=data)
