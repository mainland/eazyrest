"""Tests of the API client and its session."""

from typing import Any, cast
from unittest.mock import patch

import pytest
import requests
import urllib3
from requests_mock import Adapter

from eazyrest import API, RedirectError


def test_api_mounts_adapter_with_retries() -> None:
    """Extra keyword arguments configure the base URL's adapter."""
    api = API("https://example.com/", max_retries=3)

    adapter = cast(
        requests.adapters.HTTPAdapter,
        api.session.get_adapter("https://example.com/users/"),
    )
    assert adapter.max_retries.total == 3


def test_api_reset_session_keeps_client_configuration() -> None:
    """Resetting the session keeps the session's configuration."""
    api = API("https://example.com/", proxy="http://proxy.example.com:3128")
    old_session = api.session
    old_session.headers["Authorization"] = "Bearer token"
    old_session.auth = ("user", "password")
    old_session.cookies.set("session", "abc")
    old_session.params = {"format": "json"}
    old_session.cert = "/path/to/client.pem"
    closed = False

    def close() -> None:
        nonlocal closed
        closed = True

    old_session.close = close  # type: ignore[method-assign]

    api.reset_session(pool_maxsize=4)

    assert api.session is not old_session
    assert closed
    assert api.session.headers["Authorization"] == "Bearer token"
    assert api.session.auth == ("user", "password")
    assert api.session.cookies.get("session") == "abc"
    assert api.session.proxies["https"] == "http://proxy.example.com:3128"
    assert api.session.params == {"format": "json"}
    assert api.session.cert == "/path/to/client.pem"


@pytest.mark.parametrize("invalid", ["base URL", "adapter argument"])
def test_api_reset_session_that_fails_keeps_the_old_session(
    invalid: str,
) -> None:
    """The old session keeps its adapters, and the replacement is closed.

    So the caller can correct the configuration and keep using the client.
    """
    base = "https://example.test/"
    with API(base) as api:
        old = api.session
        adapter = Adapter()
        adapter.register_uri("GET", base + "items", json=[])
        old.mount(base, adapter)
        replacement = requests.Session()
        with (
            patch.object(requests, "Session", return_value=replacement),
            patch.object(
                replacement, "close", wraps=replacement.close
            ) as discard,
            patch.object(adapter, "close", wraps=adapter.close) as retire,
        ):
            if invalid == "base URL":
                api.base_url = "missing-scheme"
                with pytest.raises(requests.exceptions.MissingSchema):
                    api.reset_session()
                api.base_url = base
            else:
                with pytest.raises(TypeError):
                    api.reset_session(unknown_argument=True)
            assert api.session is old
            retire.assert_not_called()
            discard.assert_called_once_with()
            assert api.get("items").json() == []


def test_requests_accept_json(requests_mock: Any) -> None:
    """A request asks for JSON, also after the session is reset."""
    api = API("https://example.com/")
    requests_mock.get("https://example.com/a", json={})

    api.get("/a")
    api.reset_session()
    api.get("/a")
    api.get("/a", headers={"Accept": "text/csv"})

    accepts = [
        request.headers["Accept"] for request in requests_mock.request_history
    ]
    assert accepts == ["application/json", "application/json", "text/csv"]


def test_api_proxy_takes_precedence_over_environment(
    requests_mock: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit proxy wins over proxy environment variables."""
    monkeypatch.setenv("HTTPS_PROXY", "http://env-proxy.example.com:9999")
    api = API("https://example.com/", proxy="http://proxy.example.com:3128")
    requests_mock.get("https://example.com/users/1", json={"id": 1})

    api.get("/users/1")

    assert requests_mock.last_request.proxies["https"] == (
        "http://proxy.example.com:3128"
    )


def test_api_without_verification_keeps_warnings_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``verify=False`` leaves urllib3's warnings to the application.

    Suppressing them would hide them for every client in the process.
    """
    disabled: list[type[Warning]] = []
    monkeypatch.setattr(urllib3, "disable_warnings", disabled.append)

    api = API("https://example.com/", verify=False)

    assert api.session.verify is False
    assert disabled == []


def test_api_reset_session_keeps_disabled_verification() -> None:
    """Resetting without ``verify`` keeps ``verify=False``."""
    api = API("https://example.com/", verify=False)

    api.reset_session()

    assert api.session.verify is False


def test_api_reset_session_can_enable_verification() -> None:
    """An explicit ``verify=True`` replaces ``verify=False``."""
    api = API("https://example.com/", verify=False)

    api.reset_session(verify=True)

    assert api.session.verify is True


def test_api_accepts_ca_bundle_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """A CA bundle path verifies certificates and keeps warnings."""
    disabled: list[type[Warning]] = []
    monkeypatch.setattr(urllib3, "disable_warnings", disabled.append)

    api = API("https://example.com/", verify="/etc/ssl/certs/internal.pem")

    assert api.session.verify == "/etc/ssl/certs/internal.pem"
    assert disabled == []


@pytest.mark.parametrize("verify", ["/etc/ssl/certs/internal.pem", False])
def test_api_verify_wins_over_environment_ca_bundle(
    requests_mock: Any, monkeypatch: pytest.MonkeyPatch, verify: bool | str
) -> None:
    """A configured ``verify`` is not replaced by an environment CA bundle.

    With ``trust_env``, requests replaces a request's ``verify`` of ``True``
    with ``REQUESTS_CA_BUNDLE`` and prefers it over the session's setting.

    Args:
        verify: Configured CA bundle path, or ``False``.
    """
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/etc/ssl/certs/public.pem")
    monkeypatch.setenv("CURL_CA_BUNDLE", "/etc/ssl/certs/public.pem")
    api = API("https://example.com/", verify=verify)
    requests_mock.get("https://example.com/users/1", json={"id": 1})

    api.get("/users/1")

    assert requests_mock.last_request.verify == verify


def test_api_default_verify_honors_environment_ca_bundle(
    requests_mock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default ``verify=True`` uses requests' environment CA bundle."""
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/etc/ssl/certs/corporate.pem")
    api = API("https://example.com/")
    requests_mock.get("https://example.com/users/1", json={"id": 1})

    api.get("/users/1")

    assert requests_mock.last_request.verify == "/etc/ssl/certs/corporate.pem"


def test_api_cookie_setter_replaces_cookies(requests_mock: Any) -> None:
    """Assigning a jar replaces the session's cookies with its cookies."""
    api = API("https://example.com/")
    api.cookies.set("stale", "old", domain="example.com", path="/")
    jar = requests.cookies.RequestsCookieJar()
    jar.set("session", "abc", domain="example.com", path="/")
    requests_mock.get("https://example.com/me", json={})

    api.cookies = jar
    jar.set("later", "x", domain="example.com", path="/")
    api.get("/me")

    assert requests_mock.last_request.headers["Cookie"] == "session=abc"


def test_api_put_uses_resolved_url(requests_mock: Any) -> None:
    """PUT requests should use the same URL resolution as other methods."""
    api = API("https://example.com/v1/")
    requests_mock.put("https://example.com/v1/users/1", json={"id": 1})

    response = api.put("/users/1", json={"name": "Ada"})

    assert response.json() == {"id": 1}


def test_api_closes_session_as_context_manager() -> None:
    """The API client should close its session on context exit."""
    api = API("https://example.com/")
    closed = False

    def close() -> None:
        nonlocal closed
        closed = True

    api.session.close = close  # type: ignore[method-assign]

    with api as entered:
        assert entered is api

    assert closed


def test_api_preserves_base_path_prefix_in_relative_requests(
    requests_mock: Any,
) -> None:
    """Relative resource paths keep the base URL path prefix."""
    api = API("https://example.com/v1/")
    requests_mock.get("https://example.com/v1/users/1", json={"id": 1})

    response = api.get("/users/1")

    assert response.json() == {"id": 1}


def test_api_allows_absolute_request_urls(requests_mock: Any) -> None:
    """Absolute URLs bypass base URL resolution."""
    api = API("https://example.com/v1/")
    requests_mock.get("https://other.example.com/users/1", json={"id": 1})

    response = api.get("https://other.example.com/users/1")

    assert response.json() == {"id": 1}


def test_api_rejects_invalid_default_write_mode() -> None:
    """API defaults should validate supported write modes."""
    with pytest.raises(ValueError, match="Unsupported write mode"):
        API(
            "https://example.com/",
            default_write_mode=cast(Any, "later"),
        )


def test_write_mode_and_certificate_positional_arguments() -> None:
    """The default mode follows the proxy and precedes TLS verification."""
    api = API("https://example.com/", None, "eager", "/tmp/test-ca.pem")
    assert api.default_write_mode == "eager"
    assert api.session.verify == "/tmp/test-ca.pem"


def test_package_reports_its_version() -> None:
    """``eazyrest.__version__`` is the installed distribution's version."""
    import importlib.metadata

    import eazyrest

    assert eazyrest.__version__ == importlib.metadata.version("eazyrest")


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize("status", [301, 304, 307, 308])
def test_a_write_refuses_a_redirect(
    requests_mock: Any, method: str, status: int
) -> None:
    """A write stops at its first response even when asked to follow."""
    api = API("https://example.com/")
    requests_mock.register_uri(
        method,
        "https://example.com/item",
        status_code=status,
        headers={"Location": "/next"},
    )
    with pytest.raises(RedirectError) as error:
        getattr(api, method)("item", allow_redirects=True)
    assert isinstance(error.value, requests.HTTPError)
    assert error.value.response is not None
    assert error.value.response.status_code == status
    assert requests_mock.call_count == 1


def test_get_can_still_follow_a_redirect(requests_mock: Any) -> None:
    """A GET follows the session's normal redirect policy."""
    api = API("https://example.com/")
    requests_mock.get(
        "https://example.com/item",
        status_code=307,
        headers={"Location": "/next"},
    )
    requests_mock.get("https://example.com/next", json={"id": 1})
    assert api.get("item").json() == {"id": 1}
    assert requests_mock.call_count == 2


def test_api_raise_for_response_allows_success_statuses() -> None:
    """The public hook should not raise for successful responses."""
    api = API("https://example.com/")
    response = requests.Response()
    response.status_code = 204
    response.url = "https://example.com/items/1"
    response.reason = "No Content"

    api.raise_for_response(response)


def test_api_raise_for_response_raises_http_error_for_failures() -> None:
    """The public hook should preserve default requests error behavior."""
    api = API("https://example.com/")
    response = requests.Response()
    response.status_code = 404
    response.url = "https://example.com/items/1"
    response.reason = "Not Found"
    response.request = requests.Request(
        "GET", "https://example.com/items/1"
    ).prepare()

    with pytest.raises(requests.HTTPError):
        api.raise_for_response(response)


def test_api_uses_raise_for_response_hook_in_requests(
    requests_mock: Any,
) -> None:
    """Request methods should route response validation through the hook."""

    class HookedAPI(API):
        def raise_for_response(
            self, resp: requests.Response, **kwargs: Any
        ) -> None:
            if resp.status_code == 418:
                raise RuntimeError("teapot")

            super().raise_for_response(resp)

    api = HookedAPI("https://example.com/")
    requests_mock.get("https://example.com/brew", status_code=418)

    with pytest.raises(RuntimeError, match="teapot"):
        api.get("/brew")


def test_api_skips_raise_for_response_hook_for_successes(
    requests_mock: Any,
) -> None:
    """Successful request paths should return before calling the hook."""

    class HookedAPI(API):
        def raise_for_response(
            self, resp: requests.Response, **kwargs: Any
        ) -> None:
            raise AssertionError("raise_for_response() should not be called")

    api = HookedAPI("https://example.com/")
    requests_mock.get(
        "https://example.com/ok", status_code=200, json={"ok": True}
    )

    response = api.get("/ok")

    assert response.json() == {"ok": True}


def test_raise_for_response_override_may_accept_a_failure(
    requests_mock: Any,
) -> None:
    """An override that returns lets the failed response through."""

    class LenientAPI(API):
        def raise_for_response(
            self, resp: requests.Response, **kwargs: Any
        ) -> None:
            if resp.status_code != 404:
                super().raise_for_response(resp)

    api = LenientAPI("https://example.com/")
    requests_mock.get("https://example.com/missing", status_code=404)

    assert api.get("/missing").status_code == 404
