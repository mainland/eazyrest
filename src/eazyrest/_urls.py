"""The one reading of a URL, and the one rule for what a message shows of it.

Every URL that eazyrest parses is parsed here, as requests prepares it, and
every message, ``repr()``, and exception argument that names a URL builds the
name here, by where the URL came from. No other module parses a URL or decides
what is shown of one.
"""

from __future__ import annotations

import enum
from typing import NamedTuple
from urllib.parse import unquote_to_bytes, urlparse, urlsplit

import requests

_DEFAULT_PORTS = {"http": 80, "https": 443}

_Origin = tuple[str, str, int]
"""The scheme, host, and port of an HTTP or HTTPS URL."""


class _ServerURL(NamedTuple):
    """The components of a URL after requests has prepared it."""

    url: str
    scheme: str
    host: str | None
    port: int | None
    sendable: bool

    @property
    def is_http(self) -> bool:
        """Whether the URL names an HTTP or HTTPS host."""
        return self.host is not None

    @property
    def origin(self) -> _Origin | None:
        """Return the HTTP origin with the scheme's default port filled in."""
        if self.host is None or self.port is None:
            return None
        return self.scheme, self.host, self.port

    @property
    def origin_text(self) -> str:
        """What a message quotes of an HTTP or HTTPS URL that it refuses.

        The text is built from the parts of the reading and not from the URL's
        text, so it holds no user, password, path, query, or fragment. It is
        ``scheme://host``, with ``:port`` unless the port is the scheme's
        default, and the host in brackets if it is an IPv6 address. Only an
        HTTP or HTTPS URL has an origin, so this is meaningful only if
        ``is_http`` is true.
        """
        host = self.host or ""
        if ":" in host:
            host = f"[{host}]"
        if self.port != _DEFAULT_PORTS.get(self.scheme):
            host = f"{host}:{self.port}"
        return f"{self.scheme}://{host}"


class Source(enum.Enum):
    """Where a URL came from, which decides what a message shows of it."""

    CALLER = "caller"
    """A URL passed to a request method, or an object's URL that eazyrest
    builds from the base URL, the class URL, and a key. A message shows its
    origin and path, and ``?...`` for a query."""
    CONFIG = "config"
    """The base URL. A message shows its origin and path. No message shows an
    entry of ``API.redirect_origins``, which can hold a credential."""
    SERVER = "server"
    """A URL of which any part a response chose: a ``Location``, the URL that a
    redirect reached, a next-page or previous-page link, or a URL read from a
    body. A message shows its origin."""


UNREADABLE = "<unreadable URL>"
"""What a message says for a URL that requests cannot prepare or send, or that
is not an HTTP or HTTPS URL, whatever its text."""


def _attempt(
    text: str | bytes,
    session: requests.Session | None,
) -> tuple[_ServerURL | None, type[requests.RequestException] | None]:
    """Prepare the URL and its credentials without sending a request."""
    request = requests.PreparedRequest()
    try:
        request.prepare_url(text, None)
        request.prepare_headers(None)
        request.prepare_auth(None)
        assert request.url is not None
        parts = urlsplit(request.url)
        scheme = parts.scheme.lower()
        if not scheme:
            return None, requests.exceptions.MissingSchema
        host = parts.hostname if scheme in _DEFAULT_PORTS else None
        port = None
        if host is not None:
            port = (
                parts.port
                if parts.port is not None
                else _DEFAULT_PORTS[scheme]
            )
        sendable = True
        if session is not None:
            try:
                session.get_adapter(request.url)
            except requests.exceptions.InvalidSchema:
                if scheme in _DEFAULT_PORTS:
                    return None, requests.exceptions.InvalidSchema
                sendable = False
        return _ServerURL(request.url, scheme, host, port, sendable), None
    except requests.exceptions.MissingSchema:
        return None, requests.exceptions.MissingSchema
    except requests.exceptions.InvalidSchema:
        return None, requests.exceptions.InvalidSchema
    except (ValueError, requests.RequestException):
        return None, requests.exceptions.InvalidURL


def _read_url(
    text: str | bytes, session: requests.Session | None = None
) -> _ServerURL | None:
    """Return the prepared URL, or ``None`` if requests cannot prepare it."""
    return _attempt(text, session)[0]


def _unreadable_error(
    text: str | bytes, session: requests.Session | None = None
) -> requests.RequestException:
    """Describe a refused URL without including it or the parser's error."""
    reading, failure = _attempt(text, session)
    if reading is not None and not reading.sendable:
        failure = requests.exceptions.InvalidSchema
    named = _shown(None, Source.CALLER)
    if failure is requests.exceptions.MissingSchema:
        return failure(f"Invalid URL {named}: no scheme was supplied")
    if failure is requests.exceptions.InvalidSchema:
        return failure(
            f"Invalid URL {named}: no connection adapter was found for its "
            "scheme"
        )
    return requests.exceptions.InvalidURL(
        f"Invalid URL {named}: requests cannot parse it"
    )


def _shown(
    url: _ServerURL | None, source: Source, *, quoted: bool = True
) -> str:
    """Return what a message quotes of a URL.

    The text is built from the parts of requests' reading, which holds only
    printable ASCII because requests percent-encodes a path and a query, so it
    never holds the URL's user or password, or the text of a URL that requests
    reads differently.

    Args:
        url: The reading, from ``_read_url()``, or ``None``.
        source: Where the URL came from. A server's URL shows its origin, a
            configured URL its origin and path, and a caller's URL its origin
            and path, with ``?...`` in place of a query.
        quoted: Whether to quote the text with ``repr()``, as a message does
            for a URL inside a sentence. A name that follows a method, as in
            ``GET https://example.com/items``, is not quoted.

    Returns:
        The text, or ``UNREADABLE`` for ``None``, for a URL whose scheme is not
        HTTP or HTTPS, and for text that is not printable ASCII. That phrase is
        never quoted.
    """
    if url is None or not url.is_http:
        return UNREADABLE
    text = url.origin_text
    if source is not Source.SERVER:
        parts = urlsplit(url.url)
        text += parts.path
        if source is Source.CALLER and parts.query:
            text += "?..."
    if not text.isascii() or not text.isprintable() or " " in text:
        return UNREADABLE
    return repr(text) if quoted else text


def _origin(text: str) -> _Origin | None:
    """Return the origin of an absolute URL, as requests would send it.

    Args:
        text: Absolute URL.

    Returns:
        Lowercased scheme, host, and port of ``text``, with the scheme's
        default port if it names none, or ``None`` if its scheme is not
        ``http`` or ``https``.

    Raises:
        requests.RequestException: If requests cannot prepare the URL, as
            ``_unreadable_error()`` describes it.
    """
    # Requests and urlsplit disagree about backslashes in an authority, so the
    # URL that requests would send is read, before it attaches credentials.
    reading = _read_url(text)
    if reading is None:
        raise _unreadable_error(text)
    return reading.origin


def _check_uri_type(uri: object, name: str) -> None:
    """Refuse a request URI that is neither ``str`` nor ``bytes``.

    This is the one rule for the type of a URI. The message names the argument
    and the type that it got, and quotes nothing of the value.

    Args:
        uri: The value given as a URI.
        name: The argument's name in the caller's signature, such as ``"uri"``
            or ``"url"``.

    Raises:
        TypeError: If ``uri`` is neither ``str`` nor ``bytes``.
    """
    if not isinstance(uri, str | bytes):
        raise TypeError(
            f"{name} must be a str or bytes, got {type(uri).__name__}"
        )


def _uri_text(uri: str | bytes) -> str:
    """Return a request URI as text, decoding ``bytes`` as requests does.

    Args:
        uri: Relative or absolute request URI, as ``str`` or ``bytes``. The
            type is checked by ``_check_uri_type()``.

    Returns:
        ``uri`` as it stands, or decoded as UTF-8 if it is ``bytes``, as
        requests decodes an absolute URI.

    Raises:
        requests.RequestException: An ``InvalidURL`` if ``uri`` is ``bytes``
            that are no UTF-8. Its message quotes none of the URI, and it has
            no cause or context.
    """
    if isinstance(uri, str):
        return uri
    try:
        return uri.decode("utf-8")
    except UnicodeDecodeError:
        pass
    raise requests.exceptions.InvalidURL("The URL is not valid UTF-8")


def _is_absolute(uri: str | bytes) -> bool:
    """Return whether a request URI names a scheme or a host.

    Args:
        uri: Relative or absolute request URI.

    Returns:
        Whether the URI is absolute, as ``urlparse()`` reads it.

    Raises:
        requests.RequestException: If ``urlparse()`` rejects the URI. Its class
            is the one that requests raises for the same text, as
            ``_unreadable_error()`` finds it, which is ``MissingSchema`` for a
            URI that requests reads as having no scheme, and its message quotes
            none of the URI.
    """
    try:
        parts = urlparse(uri)
    except ValueError:
        parts = None
    if parts is None:
        raise _unreadable_error(uri)
    return bool(parts.scheme or parts.netloc)


def _query_names(text: str) -> set[bytes]:
    """Return the names in the query of a URL, as requests sends it.

    Args:
        text: Absolute URL of a page.

    Returns:
        The query names as decoded form bytes, including names with empty
        values, or an empty set if requests cannot prepare the URL.
    """
    reading = _read_url(text)
    if reading is None:
        return set()
    return {
        unquote_to_bytes(param.partition("=")[0].replace("+", " "))
        for param in urlsplit(reading.url).query.split("&")
        if param
    }
