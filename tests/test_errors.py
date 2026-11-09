"""Tests for the exceptions that eazyrest raises for its own policies."""

from __future__ import annotations

import http.server
import pickle
import threading
from pathlib import Path
from typing import Any

import pytest
import requests

from eazyrest import (
    API,
    APIError,
    DoesNotExist,
    EazyrestError,
    FieldConversionError,
    JSONObject,
    MultipleObjectsReturned,
    NotFound,
    PaginationError,
    PrefetchNotSupported,
    RedirectError,
    ResponseShapeError,
    UsageError,
    json_object,
)
from eazyrest._errors import _response_json


@pytest.mark.parametrize(
    ("error", "bases"),
    [
        (RedirectError, (requests.HTTPError,)),
        (PaginationError, (ValueError,)),
        (ResponseShapeError, (TypeError, ValueError)),
        (UsageError, (RuntimeError,)),
        (APIError, (requests.HTTPError,)),
        (NotFound, (requests.HTTPError, DoesNotExist)),
        (PrefetchNotSupported, ()),
        (DoesNotExist, ()),
        (MultipleObjectsReturned, ()),
        (FieldConversionError, (TypeError, ValueError)),
    ],
)
def test_policy_errors_keep_the_types_they_replace(
    error: type[Exception], bases: tuple[type[Exception], ...]
) -> None:
    """Code that caught the replaced types still catches each error.

    Args:
        error: eazyrest exception class.
        bases: Exception types that ``error`` replaces.
    """
    assert issubclass(error, EazyrestError)
    for base in bases:
        assert issubclass(error, base)


class ErrorBase(JSONObject):
    """Base class for the models of these tests."""


ErrorBase.register_api(API("https://example.com/v1/"))


@json_object
class Note(ErrorBase):
    """Model whose responses these tests break."""

    class_url = "/notes/"

    id: int
    text: str


def test_refused_redirect_is_a_redirect_error(requests_mock: Any) -> None:
    """A refused redirect raises ``RedirectError`` with the redirect."""
    requests_mock.patch(
        "https://example.com/v1/notes/1/",
        status_code=301,
        headers={"Location": "https://example.com/v1/notes/1/x/"},
    )
    note = Note(json={"id": 1, "text": "a"})
    note.text = "b"

    with pytest.raises(RedirectError) as info:
        note.save()

    assert info.value.response is not None
    assert info.value.response.status_code == 301


def test_non_json_write_response_keeps_pending_updates(
    requests_mock: Any,
) -> None:
    """A write response that is not JSON raises without quoting the body."""
    requests_mock.patch(
        "https://example.com/v1/notes/1/", text="<html>secret page</html>"
    )
    note = Note(json={"id": 1, "text": "a"})
    note.text = "b"

    with pytest.raises(ResponseShapeError, match="does not hold JSON") as info:
        note.save()

    assert "secret" not in str(info.value)
    assert note._pending_updates == {"text": "b"}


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
    assert message.startswith(
        "400 Client Error: None for POST https://example.com/v1/users/"
    )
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


def test_http_errors_pickle_without_their_guards() -> None:
    """An error that holds a response pickles, without eazyrest's guards.

    The guards that check redirects are local functions, which the
    response's request would otherwise keep.
    """

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "15")
            self.end_headers()
            self.wfile.write(b'{"detail": "x"}')

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with (
            API(f"http://127.0.0.1:{server.server_port}/") as api,
            pytest.raises(APIError) as raised,
        ):
            api.get("/x", hooks={"response": lambda resp, **kwargs: resp})
    finally:
        server.shutdown()
        server.server_close()

    copy = pickle.loads(pickle.dumps(raised.value))

    assert type(copy) is APIError
    assert copy.data == {"detail": "x"}
    assert copy.response.status_code == 500


def test_error_of_a_request_with_a_stream_body_does_not_pickle(
    requests_mock: Any, tmp_path: Path
) -> None:
    """An error pickles unless its request's body is a stream.

    The request keeps an open file that was sent as the body, and a file does
    not pickle. The same request with a body of bytes does.

    Args:
        tmp_path: Directory for the file that the request sends.
    """
    api = API("https://example.com/v1/")
    requests_mock.post("https://example.com/v1/upload/", status_code=400)
    path = tmp_path / "upload.bin"
    path.write_bytes(b"dummy")

    with pytest.raises(APIError) as sent_bytes:
        api.post("/upload/", data=b"dummy")
    with path.open("rb") as stream, pytest.raises(APIError) as sent_stream:
        api.post("/upload/", data=stream)

    assert type(pickle.loads(pickle.dumps(sent_bytes.value))) is APIError
    with pytest.raises(TypeError, match="pickle"):
        pickle.dumps(sent_stream.value)


def test_errors_of_digest_authentication_pickle() -> None:
    """An error of a request sent with digest authentication pickles.

    requests keeps the handler's response hooks, which hold the thread-local
    state of ``HTTPDigestAuth``, on the request.
    """

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if "Authorization" not in self.headers:
                self.send_response(401)
                self.send_header(
                    "WWW-Authenticate",
                    'Digest realm="r", nonce="abc", qop="auth", '
                    'algorithm="MD5"',
                )
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "15")
            self.end_headers()
            self.wfile.write(b'{"detail": "x"}')

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with API(f"http://127.0.0.1:{server.server_port}/") as api:
            api.session.auth = requests.auth.HTTPDigestAuth("user", "dummy")
            with pytest.raises(APIError) as raised:
                api.get("/x")
    finally:
        server.shutdown()
        server.server_close()

    copy = pickle.loads(pickle.dumps(raised.value))

    assert copy.response.status_code == 500
    assert copy.response.history[0].status_code == 401


def test_errors_after_redirects_pickle_without_their_guards(
    requests_mock: Any,
) -> None:
    """The requests of every hop, and an error's own request, lose the guards.

    An error that a followed redirect leads to holds the redirect in its
    response's history, and requests raises ``TooManyRedirects`` from
    ``send()``, with the request that it would have sent next.
    """
    api = API("https://example.com/v1/")
    api.session.max_redirects = 2
    requests_mock.get(
        "https://example.com/v1/a",
        status_code=307,
        headers={"Location": "https://example.com/v1/b"},
    )
    requests_mock.get(
        "https://example.com/v1/b", status_code=500, json={"detail": "x"}
    )
    requests_mock.get(
        "https://example.com/v1/loop",
        status_code=307,
        headers={"Location": "https://example.com/v1/loop"},
    )

    with pytest.raises(APIError) as failed:
        api.get("/a")
    with pytest.raises(requests.TooManyRedirects) as looped:
        api.get("/loop")

    copy = pickle.loads(pickle.dumps(failed.value))
    assert copy.response.history[0].status_code == 307
    loop = pickle.loads(pickle.dumps(looped.value))
    assert type(loop) is requests.TooManyRedirects


def test_error_body_names_are_bounded_and_quoted(requests_mock: Any) -> None:
    """A server's names reach the message bounded and escaped.

    A newline or an escape sequence in a name, or in the reason phrase,
    would otherwise reach a log as written.
    """
    api = API("https://example.com/v1/")
    body = {"a\nb": 1, "b" * 1000: 2, **{f"n{i:02}": i for i in range(20)}}
    requests_mock.get(
        "https://example.com/v1/x",
        status_code=400,
        reason="Bad\x1b[31m",
        json=body,
    )

    with pytest.raises(APIError) as raised:
        api.get("/x")

    message = str(raised.value)
    assert "\n" not in message
    assert "\x1b" not in message
    assert "'a\\nb'" in message
    # Ten sorted names are shown, each of at most 40 characters.
    assert "'" + "b" * 40 + "...'" in message
    assert "b" * 41 not in message
    assert "'n07'" in message
    assert "'n08'" not in message
    assert "and 12 more" in message
    assert len(message) < 600


@pytest.mark.parametrize(
    ("names", "shown", "tail"),
    [
        (["x" * 40], "'" + "x" * 40 + "'", None),
        (["x" * 41], "'" + "x" * 40 + "...'", None),
        ([f"n{i}" for i in range(10)], "'n9'", None),
        ([f"n{i}" for i in range(11)], "'n8'", "and 1 more"),
    ],
    ids=["40_characters", "41_characters", "ten_names", "eleven_names"],
)
def test_error_body_names_at_the_bounds(
    requests_mock: Any, names: list[str], shown: str, tail: str | None
) -> None:
    """A name of 40 characters is whole, and ten names leave nothing out.

    Args:
        names: Names of the error body.
        shown: What the message must show of the last name that it names.
        tail: What it says of the names left out, or ``None`` for nothing.
    """
    api = API("https://example.com/v1/")
    requests_mock.get(
        "https://example.com/v1/x",
        status_code=400,
        json=dict.fromkeys(names, 1),
    )

    with pytest.raises(APIError) as raised:
        api.get("/x")

    message = str(raised.value)
    assert shown in message
    if tail is None:
        assert "more" not in message
    else:
        assert tail in message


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


@pytest.mark.parametrize("method", ["GET", "PATCH"])
def test_a_scalar_response_keeps_the_http_response(
    requests_mock: Any, method: str
) -> None:
    """A load or save keeps the response when its JSON is a scalar."""
    requests_mock.register_uri(
        method, "https://example.com/v1/notes/1/", json=7
    )
    if method == "GET":
        with pytest.raises(ResponseShapeError) as caught:
            _ = Note(id=1).text
    else:
        note = Note(json={"id": 1, "text": "a"})
        note.text = "b"
        with pytest.raises(ResponseShapeError) as caught:
            note.save()
    assert caught.value.response is not None
    assert caught.value.response.json() == 7


@pytest.mark.parametrize(
    "error", [DoesNotExist("gone"), MultipleObjectsReturned("several")]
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


@pytest.mark.parametrize(
    ("rows", "error"),
    [([], DoesNotExist), ([{"id": 1}] * 2, MultipleObjectsReturned)],
)
def test_lookup_errors_name_the_fields(
    requests_mock: Any, rows: list[dict[str, int]], error: type[Exception]
) -> None:
    """A lookup describes its model and field names without their values."""
    requests_mock.get("https://example.com/v1/notes/", json=rows)
    with pytest.raises(error, match="Note matching text") as caught:
        Note.get(text="private")
    assert "private" not in str(caught.value)


def test_a_body_that_is_not_json_is_refused_with_its_response(
    requests_mock: Any,
) -> None:
    """The error holds the response, whose body the message does not quote."""
    requests_mock.get(
        "https://example.com/v1/notes/1/", text="<html>secret page</html>"
    )

    with pytest.raises(ResponseShapeError, match="does not hold JSON") as info:
        _ = Note(id=1).text

    assert info.value.response is not None
    assert info.value.response.text == "<html>secret page</html>"
    assert info.value.response.url == "https://example.com/v1/notes/1/"


def test_a_hook_that_refuses_decoded_json_holds_no_response(
    requests_mock: Any,
) -> None:
    """A refusal raised from decoded JSON has no response to hold."""
    requests_mock.get("https://example.com/v1/notes/", json="not a page")

    with pytest.raises(ResponseShapeError, match="expected a list") as info:
        list(Note.filter())

    assert info.value.response is None
    assert ResponseShapeError("refused").response is None


def test_a_response_shape_error_pickles_with_its_response(
    requests_mock: Any,
) -> None:
    """The response reaches another process with the error."""
    requests_mock.get("https://example.com/v1/notes/1/", text="not json")

    with pytest.raises(ResponseShapeError) as info:
        _ = Note(id=1).text
    copy = pickle.loads(pickle.dumps(info.value))

    assert type(copy) is ResponseShapeError
    assert str(copy) == str(info.value)
    assert copy.response is not None
    assert copy.response.status_code == 200
    assert copy.response.text == "not json"


def test_a_response_shape_error_may_have_no_response() -> None:
    """An error from decoded JSON in a hook holds none."""
    assert ResponseShapeError("not one object").response is None


def test_error_messages_of_a_url_without_credentials_show_its_path(
    requests_mock: Any,
) -> None:
    """A URL that has no user and password shows its path and a marker."""
    api = API("https://example.com/v1/")
    requests_mock.get("https://example.com/v1/x?a=b", status_code=500)

    with pytest.raises(APIError) as raised:
        api.get("/x?a=b")

    assert "for GET https://example.com/v1/x?..." in str(raised.value)


def test_caller_url_shows_a_marker_for_its_query_in_each_message(
    requests_mock: Any,
) -> None:
    """A request that no redirect reached shows its origin and path.

    A query shows as ``?...``.
    """
    api = API("https://api.test/")
    requests_mock.get("https://api.test/a", status_code=403)
    requests_mock.get("https://api.test/b", content=b"not json")

    with pytest.raises(APIError) as failed:
        api.get("a?key=GIVEN")
    with pytest.raises(ResponseShapeError) as shaped:
        _response_json(api.get("b?key=GIVEN"))
    assert str(failed.value).endswith("for GET https://api.test/a?...")
    assert str(shaped.value).startswith(
        "The response to GET https://api.test/b?..., with status 200"
    )
