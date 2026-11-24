"""HTTP API client primitives for eazyrest."""

from __future__ import annotations

from collections.abc import (
    Callable,
    Iterable,
    Iterator,
    Mapping,
    MutableMapping,
)
from http.cookiejar import CookieJar
from types import MappingProxyType
from typing import Any, NamedTuple, Self
from urllib.parse import unquote_to_bytes, urlparse, urlsplit

import requests
import requests.adapters
import requests.cookies
from requests.structures import CaseInsensitiveDict

from ._errors import RedirectError, _api_error, _is_failure
from ._urls import _check_uri_type, _uri_text
from .write_mode import WriteMode, validate_write_mode

__all__ = ["API"]

# The configuration that reset_session() copies to a new session. These are the
# attributes of requests.Session.__attrs__ other than adapters, which hold the
# connection pools.
_SESSION_SETTINGS = (
    "headers",
    "cookies",
    "auth",
    "proxies",
    "hooks",
    "params",
    "verify",
    "cert",
    "stream",
    "trust_env",
    "max_redirects",
)

# Instrumentation can replace Session.request with a forwarding wrapper.
_REQUEST_OPTION_NAMES = frozenset(
    {
        "allow_redirects",
        "auth",
        "cert",
        "cookies",
        "data",
        "files",
        "headers",
        "hooks",
        "json",
        "params",
        "proxies",
        "stream",
        "timeout",
        "verify",
    }
)


_DEFAULT_PORTS = {"http": 80, "https": 443}
_Origin = tuple[str, str, int]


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
    if failure is requests.exceptions.MissingSchema:
        return failure("Invalid URL: no scheme was supplied")
    if failure is requests.exceptions.InvalidSchema:
        return failure("Invalid URL: no connection adapter was found")
    return requests.exceptions.InvalidURL(
        "Invalid URL: requests cannot parse it"
    )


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


def _drop_response_hooks(resp: Any, request: Any = None) -> None:
    """Remove the response hooks from the requests of a response.

    A sent request's response hooks have run. They can hold objects that
    cannot be pickled, such as a local function or the
    thread-local state of ``requests.auth.HTTPDigestAuth``,
    so a response that keeps them, or an error that holds such a response or
    request, could not reach another process.

    Args:
        resp: Response, with its history, or ``None``.
        request: A request that an error holds, or ``None``.
    """
    requests_sent = [request]
    if isinstance(resp, requests.Response):
        requests_sent += [hop.request for hop in (*resp.history, resp)]
    for sent in requests_sent:
        hooks = getattr(sent, "hooks", None)
        if isinstance(hooks, dict) and hooks.get("response"):
            hooks["response"] = []


def _response_hooks(hooks: Any) -> list[Callable[..., Any]]:
    """Return response hooks as a list, as requests accepts them.

    Args:
        hooks: A response hook, a sequence of them, or ``None``.

    Returns:
        A new list of the hooks.
    """
    if hooks is None:
        return []
    if callable(hooks):
        return [hooks]
    return list(hooks)


class _DeferredResponseHooks:
    """Let a lookup and creation share callbacks read by the lookup."""

    def __init__(self, source: Iterable[Callable[..., Any]]) -> None:
        """Keep the source available until a request asks for its callbacks.

        Args:
            source: A response-hook iterable shared by the two requests.
        """
        self._source = source
        self._callbacks: list[Callable[..., Any]] | None = None

    def __iter__(self) -> Iterator[Callable[..., Any]]:
        """Return the callbacks, capturing them on the first enumeration."""
        callbacks = self._callbacks
        if callbacks is None:
            callbacks = _response_hooks(self._source)
            self._callbacks = callbacks
        return iter(callbacks)


def _reusable_response_hooks(
    options: Mapping[str, Any], *, defer: bool = False
) -> dict[str, Any]:
    """Keep hooks that a single-pass iterable supplies for multiple requests.

    Args:
        options: Checked options that more than one request may use.
        defer: Read the iterable on its first use, after lookup validation.

    Returns:
        A copy of the options with reusable response hooks.
    """
    reusable = dict(options)
    hooks = reusable.get("hooks")
    if hooks is not None:
        response = hooks.get("response")
        kind = type(response)
        if (
            response is not None
            and kind is not list
            and kind is not tuple
            and not callable(response)
        ):
            response = (
                _DeferredResponseHooks(response)
                if defer
                else _response_hooks(response)
            )
            reusable["hooks"] = {**hooks, "response": response}
    return reusable


# Request options that are merged by name or by event, so that a value of
# another type cannot be merged over the options of an open block.
_MERGED_OPTION_NAMES = ("headers", "hooks")


def _check_mergeable_options(options: Mapping[str, Any]) -> None:
    """Refuse a ``headers`` or ``hooks`` option that cannot be merged.

    This is the one check of which values merge. ``None`` stays allowed, as it
    means the option is absent. Other values of the options that ``requests``
    refuses itself, such as a header value of the wrong type or an unknown hook
    event, are left to it.

    Args:
        options: Request options given as ``request_options``, to a
            ``write_options()`` block, or to a view, or laid over them.

    Raises:
        TypeError: If ``headers`` or ``hooks`` is set to something other than a
            mapping or ``None``, a header's name is neither ``str`` nor
            ``bytes``, or an entry of ``hooks`` is neither ``None``, a
            callable, nor an iterable.
    """
    for name in _MERGED_OPTION_NAMES:
        value = options.get(name)
        if value is None:
            continue
        if not isinstance(value, Mapping):
            raise TypeError(
                f"The {name} request option must be a mapping, got "
                f"{type(value).__name__}"
            )
        if name == "headers":
            for header in value:
                if not isinstance(header, str | bytes):
                    raise TypeError(
                        "The headers request option must be a mapping from "
                        "names that are str or bytes, got a name of type "
                        f"{type(header).__name__}"
                    )
        else:
            for event, entry in value.items():
                if entry is None or callable(entry):
                    continue
                if not isinstance(entry, Iterable):
                    raise TypeError(
                        "The hooks request option must map each event to a "
                        f"callable or an iterable of callables, got "
                        f"{type(entry).__name__} for {event!r}"
                    )


def _header_name_key(name: str | bytes) -> str | bytes:
    """Return the case-insensitive key for a text or byte header name.

    Requests converts byte names to text when preparing headers. Compare
    earlier layers the same way. Leave undecodable names for Requests to
    validate if they reach the prepared request.

    Args:
        name: Header name from an option or the session.

    Returns:
        A common key for case variants of an ASCII name.
    """
    if isinstance(name, bytes) and name.isascii():
        name = name.decode("ascii")
    return name.lower()


def _remove_session_header_aliases(
    headers: MutableMapping[str | bytes, Any],
    session_headers: Mapping[Any, Any],
) -> None:
    """Remove an overridden session spelling that Requests keeps separate.

    Requests drops ``None`` entries before converting byte names to text. Mark
    the session's spelling for removal if the request uses the other type,
    while preserving the caller's chosen spelling and value.

    Args:
        headers: The merged request headers that this request owns.
        session_headers: The lower header settings, which stay in the session.
    """
    request_names = {_header_name_key(name): name.lower() for name in headers}
    for name in session_headers:
        if isinstance(name, str | bytes):
            session_name = name.lower()
            if (
                request_names.get(_header_name_key(name), session_name)
                != session_name
            ):
                headers[name] = None


def _merge_request_options(
    base: Mapping[str, Any], override: Mapping[str, Any]
) -> dict[str, Any]:
    """Return request options with ``override`` applied over ``base``.

    Headers are merged, matching text and byte names without regard to case.
    Hooks are combined per event, with ``base``'s first. Both are merged
    whenever ``override`` holds a mapping, an empty one included. A value of
    ``None`` means the option is absent, whichever option it is, so
    ``override``'s ``None`` keeps ``base``'s value, as requests does with the
    options of a session. For any other option, ``override``'s value wins. An
    option whose merged value is ``None`` is left out, whether or not ``base``
    holds a value for it. An unknown keyword is kept for requests to accept or
    reject, even when its value is ``None``. Thus ``None`` for a request option
    never reaches requests, which would read ``allow_redirects=None`` as false
    and ``timeout=None`` as no limit. A header whose value is ``None`` is kept,
    so requests still removes that header from the session's.

    Args:
        base: Options that apply unless ``override`` sets them.
        override: Options that take precedence.

    Returns:
        The merged options, as a new dict that holds no request option whose
        value is ``None``.

    Raises:
        TypeError: If either holds ``headers`` or ``hooks`` that is neither a
            mapping nor ``None``, so that it cannot be merged, or a header name
            or hook entry of the wrong type.
    """
    _check_mergeable_options(base)
    _check_mergeable_options(override)
    merged = {
        name: value
        for layer in (base, override)
        for name, value in layer.items()
        if value is not None or name not in _REQUEST_OPTION_NAMES
    }
    header_layers = [
        layer["headers"]
        for layer in (base, override)
        if layer.get("headers") is not None
    ]
    if header_layers:
        entries = {
            _header_name_key(name): (name, value)
            for headers in header_layers
            for name, value in headers.items()
        }
        merged["headers"] = CaseInsensitiveDict(entries.values())
    if base.get("hooks") is not None and override.get("hooks") is not None:
        merged["hooks"] = {
            event: [
                *_response_hooks(base["hooks"].get(event)),
                *_response_hooks(override["hooks"].get(event)),
            ]
            for event in {*base["hooks"], *override["hooks"]}
        }
    return merged


# The methods whose requests follow redirects. A redirect answers any other
# method without the effect that the request asked for, or with an effect that
# the server performed elsewhere, so a write never follows one.
_FOLLOWING_METHODS = frozenset({"GET"})


class API:
    """HTTP client wrapper for REST APIs.

    The class wraps a ``requests.Session`` and automatically joins request
    paths against ``base_url`` while applying a default timeout.
    """

    base_url: str
    """Base API URL."""

    session: requests.Session
    """Session object for API requests."""

    timeout: float | tuple[float, float] | None = 10.0
    """Default request timeout in seconds, as requests accepts it.

    A pair gives the connect and read timeouts separately, and ``None`` waits
    forever. A request's own ``timeout`` argument takes precedence.
    """

    trailing_slash: bool = True
    """Whether object URLs end with a slash, as in ``/users/1/``.

    Django REST Framework's routers use a trailing slash. Set this to
    ``False``, on an instance or in a subclass, for an API whose object URLs
    have none, as in ``/users/1``.
    """

    default_write_mode: WriteMode
    """Default write mode inherited by newly created model instances."""

    def __init__(
        self,
        url: str,
        proxy: str | None = None,
        default_write_mode: WriteMode = "lazy",
        verify: bool | str = True,
        **kwargs: Any,
    ):
        """Initialize an API client.

        Args:
            url: Base URL for the API.
            proxy: Optional proxy URL for both HTTP and HTTPS traffic.
            default_write_mode: Default model write mode used when a
                ``JSONObject`` instance does not override it explicitly.
            verify: Whether TLS certificates should be verified, or the path of
                a CA bundle to verify them with, as for requests. A path or
                ``False`` takes precedence over the ``REQUESTS_CA_BUNDLE`` and
                ``CURL_CA_BUNDLE`` environment variables, which requests
                otherwise uses. When ``False``, urllib3 warns with an
                ``InsecureRequestWarning`` for each request, unless a warnings
                filter ignores it.
            kwargs: If present, these are forwarded to a new
                ``requests.adapters.HTTPAdapter`` and mounted on the session.
                This allows for configuring connection pooling parameters,
                e.g., ``pool_connections`` and ``pool_maxsize``, and retries,
                with ``max_retries``. To change the request timeout, set the
                ``timeout`` attribute instead.
        """
        self.base_url = url
        self.default_write_mode = validate_write_mode(default_write_mode)

        self.reset_session(verify=verify, **kwargs)

        if proxy is not None:
            self.set_proxy(proxy)

    @property
    def cookies(self) -> requests.cookies.RequestsCookieJar:
        """The session's cookie jar.

        Assigning a jar replaces the session's cookies with a copy of its
        cookies. To add cookies, call ``api.cookies.update(jar)`` or
        ``api.cookies.set(name, value)``.
        """
        return self.session.cookies

    @cookies.setter
    def cookies(self, cookies: CookieJar) -> None:
        """Replace the session's cookies.

        Args:
            cookies: Cookie jar whose cookies the session uses instead of its
                own.
        """
        jar = requests.cookies.RequestsCookieJar()
        jar.update(cookies)
        self.session.cookies = jar

    def set_proxy(self, proxy: str) -> None:
        """Configure an HTTP/HTTPS proxy for subsequent requests.

        The proxy takes precedence over proxy environment variables such as
        ``HTTPS_PROXY``.

        Args:
            proxy: Proxy URL to apply to both ``http`` and ``https`` schemes.
        """
        proxies = {"http": proxy, "https": proxy}

        self.session.proxies.update(proxies)

    def reset_session(
        self, verify: bool | str | None = None, **kwargs: Any
    ) -> None:
        """Replace the underlying ``requests.Session``.

        The new session keeps the configuration of the session it replaces,
        including its headers, authentication, cookies, proxies, query
        parameters, hooks, and TLS settings. It does not keep connection pools
        or mounted adapters. The replaced session is closed once the new one is
        set up. A reset that raises closes the new session and leaves the
        client's session as it was. A first session asks for JSON with
        ``Accept: application/json``, which a request may override.

        Args:
            verify: Whether TLS certificates should be verified, or the path of
                a CA bundle to verify them with. If omitted, the new session
                keeps the replaced session's setting, and a first session
                verifies certificates.
            kwargs: If present, these are forwarded to a new
                ``requests.adapters.HTTPAdapter`` and mounted on the session.
                This allows for configuring connection pooling parameters,
                e.g., ``pool_connections`` and ``pool_maxsize``.

        Raises:
            TypeError: If ``kwargs`` name an argument that ``HTTPAdapter`` does
                not take.
        """
        session = requests.Session()

        old_session: requests.Session | None = getattr(self, "session", None)
        try:
            if old_session is not None:
                for name in _SESSION_SETTINGS:
                    setattr(session, name, getattr(old_session, name))
            else:
                # A server that negotiates content, such as Django REST
                # Framework's browsable API, would otherwise answer with HTML.
                session.headers["Accept"] = "application/json"

            if verify is not None:
                session.verify = verify

            # Adapt session for multiple connections
            if len(kwargs) != 0:
                url = urlparse(self.base_url)

                adapter = requests.adapters.HTTPAdapter(**kwargs)
                session.mount(url.scheme + "://", adapter)
        except BaseException:
            session.close()
            raise

        self.session = session
        if old_session is not None:
            old_session.close()

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self.session.close()

    def __enter__(self) -> Self:
        """Return this API client for use as a context manager.

        Returns:
            This API client.
        """
        return self

    def __exit__(self, *args: object) -> None:
        """Close the session when leaving a context-manager block.

        Args:
            args: Exception type, value, and traceback of the block, which are
                ignored.
        """
        self.close()

    def _check_response(self, resp: requests.Response) -> requests.Response:
        """Validate an HTTP response.

        Args:
            resp: Response object to validate.

        Returns:
            The same response when status code indicates success.

        Raises:
            requests.HTTPError: If the response status indicates failure.
        """
        if not _is_failure(resp.status_code):
            return resp

        self.raise_for_response(resp)
        return resp

    def raise_for_response(
        self, resp: requests.Response, **kwargs: Any
    ) -> None:
        """Raise an exception if ``resp`` represents a failed request.

        The default raises ``NotFound`` for a 404 and ``APIError`` for any
        other failure. Both are ``requests.HTTPError``, and they hold the
        response's JSON body as ``data``. Subclasses can override this hook to
        translate API-specific error payloads into exception types of their
        own. An override should raise a subclass of ``APIError``, and of
        ``NotFound`` for a 404, because eazyrest relies on ``NotFound`` being
        ``DoesNotExist`` when it loads an object that the server deleted, and
        callers catch ``APIError``.

        Args:
            resp: Response object to validate.
            **kwargs: Context a later release may pass.

        Raises:
            NotFound: If the response status is 404.
            APIError: If the response status indicates another failure.
        """
        if not _is_failure(resp.status_code):
            return
        raise _api_error(resp)

    def resolve_url(self, uri: str) -> str:
        """Resolve a text or UTF-8 byte URI against the API base path.

        Args:
            uri: Relative or absolute request URI.

        Returns:
            The resolved URL as text. An absolute URI keeps its own host.

        Raises:
            TypeError: If the URI is neither text nor bytes.
            requests.RequestException: If a byte URI is not UTF-8 or its
                authority cannot be parsed.
        """
        _check_uri_type(uri, "uri")
        text = _uri_text(uri)
        if _is_absolute(text):
            return text

        return f"{self.base_url.rstrip('/')}/{text.lstrip('/')}"

    def _scoped(self, options: Mapping[str, Any]) -> _ScopedAPI:
        """Return a view of this client that sends ``options`` with requests.

        Args:
            options: Request options, as for ``requests.Session.request()``.

        Returns:
            The view, which sends every request through this client.

        Raises:
            TypeError: If ``options`` hold ``headers`` or ``hooks`` that cannot
                be merged.
        """
        _check_mergeable_options(options)
        return _ScopedAPI(self, options)

    def _send(
        self,
        method: str,
        send: Callable[..., requests.Response],
        uri: str,
        /,
        *args: Any,
        **kwargs: Any,
    ) -> requests.Response:
        """Send a request with this client's defaults and check the response.

        Args:
            method: The request's method, as ``"GET"``, which an error names.
            send: Session method that sends the request with that method.
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``send``.
            **kwargs: Keyword arguments forwarded to ``send``. An option that
                is ``None`` is absent, so the API's own ``timeout``,
                ``verify``, and ``proxies`` apply, then requests' defaults.

        Returns:
            Validated HTTP response.

        Raises:
            requests.HTTPError: If ``raise_for_response()`` raises it for the
                response.
            requests.RequestException: A ``MissingSchema``, ``InvalidSchema``,
                or ``InvalidURL`` if requests cannot prepare the URL or has no
                adapter for it, so that nothing was sent. Its message quotes
                none of the URL, and it has no ``__cause__`` or
                ``__context__``.
            TypeError: If ``headers`` or ``hooks`` in ``kwargs`` is no mapping.
                The request is not sent.
        """
        # The API's own settings stand where a session's would, so a request
        # that passes None for one leaves it in force. The session's verify and
        # proxies go with the request because requests lets the environment
        # (REQUESTS_CA_BUNDLE, CURL_CA_BUNDLE, and proxy variables) override a
        # session's setting but not a request's. requests adds environment
        # proxies to the dict it receives, so pass a copy.
        defaults: dict[str, Any] = {"timeout": self.timeout}
        if self.session.verify is not True:
            defaults["verify"] = self.session.verify
        if self.session.proxies:
            defaults["proxies"] = dict(self.session.proxies)
        kwargs = _merge_request_options(defaults, kwargs)
        headers = kwargs.get("headers")
        if headers and isinstance(self.session.headers, Mapping):
            _remove_session_header_aliases(headers, self.session.headers)
        url = self.resolve_url(uri)
        # Prepare the URL as requests will, before anything is sent, so that an
        # error that requests raises for it, which can quote it, is not the
        # request's. An error from the request itself keeps its own type.
        reading = _read_url(url, self.session)
        if reading is None or not reading.sendable:
            raise _unreadable_error(url, self.session)
        hooks = kwargs.get("hooks")
        if hooks is not None:
            callbacks = _response_hooks(hooks.get("response"))
            kwargs["hooks"] = {**hooks, "response": callbacks}
        write = method.upper() not in _FOLLOWING_METHODS
        if write:
            kwargs["allow_redirects"] = False
        try:
            resp = send(url, *args, **kwargs)
        except requests.RequestException as err:
            _drop_response_hooks(err.response, err.request)
            raise
        _drop_response_hooks(resp)
        if write and 300 <= resp.status_code < 400:
            resp.close()
            raise RedirectError(
                f"{method} returned status {resp.status_code}, so the write "
                "was not confirmed",
                response=resp,
            )
        return self._check_response(resp)

    def get(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``GET`` request.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``requests.Session.get``.
            **kwargs: Keyword arguments forwarded to ``requests.Session.get``.

        Returns:
            Validated HTTP response.

        Raises:
            APIError: If the status reports a failure, or ``NotFound`` for a
                404, as ``raise_for_response()`` raises them.
            requests.RequestException: If the request fails to send, as
                ``requests.ConnectionError`` does.
        """
        return self._send("GET", self.session.get, uri, *args, **kwargs)

    def post(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``POST`` request.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``requests.Session.post``.
            **kwargs: Keyword arguments forwarded to ``requests.Session.post``.

        Returns:
            Validated HTTP response.

        Raises:
            APIError: As for ``get()``.
            requests.RequestException: As for ``get()``.
        """
        return self._send("POST", self.session.post, uri, *args, **kwargs)

    def patch(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``PATCH`` request.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to
                ``requests.Session.patch``.
            **kwargs: Keyword arguments forwarded to
                ``requests.Session.patch``.

        Returns:
            Validated HTTP response.

        Raises:
            APIError: As for ``get()``.
            requests.RequestException: As for ``get()``.
        """
        return self._send("PATCH", self.session.patch, uri, *args, **kwargs)

    def put(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``PUT`` request.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``requests.Session.put``.
            **kwargs: Keyword arguments forwarded to ``requests.Session.put``.

        Returns:
            Validated HTTP response.

        Raises:
            APIError: As for ``get()``.
            requests.RequestException: As for ``get()``.
        """
        return self._send("PUT", self.session.put, uri, *args, **kwargs)

    def delete(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``DELETE`` request.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to
                ``requests.Session.delete``.
            **kwargs: Keyword arguments forwarded to
                ``requests.Session.delete``.

        Returns:
            Validated HTTP response.

        Raises:
            APIError: As for ``get()``.
            requests.RequestException: As for ``get()``.
        """
        return self._send("DELETE", self.session.delete, uri, *args, **kwargs)


class _ScopedAPI:
    """A view that adds request options and delegates to the original API."""

    __slots__ = ("_api", "_request_options")

    _api: API
    _request_options: Mapping[str, Any]

    def __init__(self, api: API, options: Mapping[str, Any]) -> None:
        """Wrap ``api`` with the options that its requests send.

        Args:
            api: The client that sends the requests.
            options: Request options that every request sends.
        """
        object.__setattr__(self, "_api", api)
        object.__setattr__(
            self,
            "_request_options",
            MappingProxyType(_reusable_response_hooks(options)),
        )

    def __setattr__(self, name: str, value: Any) -> None:
        """Refuse to assign an attribute, which the ``API`` would not see.

        Args:
            name: Attribute name.
            value: Value that was assigned.

        Raises:
            AttributeError: Always.
        """
        raise AttributeError(
            f"cannot assign {name!r} on a request-scoped view of an API. "
            "Assign it on the API"
        )

    def __getattr__(self, name: str) -> Any:
        """Read an attribute that the view does not define from the ``API``.

        Args:
            name: Attribute name.

        Returns:
            The ``API``'s attribute.
        """
        return getattr(object.__getattribute__(self, "_api"), name)

    def __reduce__(self) -> tuple[Any, ...]:
        """Rebuild the view from its ``API`` and a plain dict of its options.

        Copying, deep-copying, and pickling use this, since the options are
        held in a read-only mapping that cannot be pickled. A deep copy
        deep-copies the ``API``, as for any object that holds one.

        Returns:
            The class and the arguments that build an equal view.
        """
        return (_ScopedAPI, (self._api, dict(self._request_options)))

    def __repr__(self) -> str:
        """Return the view's API.

        Returns:
            Representation of the view.
        """
        return f"<request-scoped view of {self._api!r}>"

    def _scoped(self, options: Mapping[str, Any]) -> _ScopedAPI:
        """Return a view of the same API with more options.

        Args:
            options: Request options that take precedence over this view's.

        Returns:
            The view, whose options are these merged over this view's.
        """
        return _ScopedAPI(
            self._api, _merge_request_options(self._request_options, options)
        )

    def _send(
        self,
        send: Callable[..., requests.Response],
        uri: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> requests.Response:
        """Send a request with the API's method, adding this view's options.

        Args:
            send: The API's method for the request's HTTP method.
            uri: Relative or absolute request URI.
            args: Positional arguments for the method.
            kwargs: Keyword arguments for the method, which take precedence
                over this view's options.

        Returns:
            Validated HTTP response.
        """
        return send(
            uri, *args, **_merge_request_options(self._request_options, kwargs)
        )

    def get(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``GET`` request through the API with this view's options.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``API.get``.
            **kwargs: Keyword arguments forwarded to ``API.get``.

        Returns:
            Validated HTTP response.
        """
        return self._send(self._api.get, uri, args, kwargs)

    def post(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``POST`` request through the API with this view's options.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``API.post``.
            **kwargs: Keyword arguments forwarded to ``API.post``.

        Returns:
            Validated HTTP response.
        """
        return self._send(self._api.post, uri, args, kwargs)

    def patch(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``PATCH`` request through the API with this view's options.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``API.patch``.
            **kwargs: Keyword arguments forwarded to ``API.patch``.

        Returns:
            Validated HTTP response.
        """
        return self._send(self._api.patch, uri, args, kwargs)

    def put(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``PUT`` request through the API with this view's options.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``API.put``.
            **kwargs: Keyword arguments forwarded to ``API.put``.

        Returns:
            Validated HTTP response.
        """
        return self._send(self._api.put, uri, args, kwargs)

    def delete(self, uri: str, *args: Any, **kwargs: Any) -> requests.Response:
        """Issue a ``DELETE`` request through the API with this view's options.

        Args:
            uri: Relative or absolute request URI.
            *args: Positional arguments forwarded to ``API.delete``.
            **kwargs: Keyword arguments forwarded to ``API.delete``.

        Returns:
            Validated HTTP response.
        """
        return self._send(self._api.delete, uri, args, kwargs)
