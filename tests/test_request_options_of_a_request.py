"""One rule says which request options a query or a write may set.

A caller may set the options that requests takes, but not a body or response
streaming, and not the query parameters of a query. A write takes ``params``.
The checks run in one order for both kinds of request.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from eazyrest import API, JSONObject, json_object
from eazyrest._models import _checked_request_options

BASE = "https://example.com/v1/"


@json_object
class Note(JSONObject):
    """Model whose requests the tests send."""

    class_url = "/notes/"

    id: int
    text: str


Note.register_api(API(BASE))

Call = Callable[[dict[str, Any]], object]


@pytest.mark.parametrize("kind", ["query", "write"])
@pytest.mark.parametrize(
    "options",
    [
        {},
        {"timeout": 5},
        {"headers": {"X": "1"}},
        {"allow_redirects": False, "verify": False},
    ],
)
def test_both_kinds_take_the_options_that_requests_takes(
    kind: Any, options: dict[str, Any]
) -> None:
    """A copy of the options comes back."""
    assert _checked_request_options(options, kind) == options
    assert _checked_request_options(options, kind) is not options


def test_a_false_stream_is_dropped_by_a_query_and_kept_by_a_write() -> None:
    """Asking for no streaming is what a query does anyway."""
    assert _checked_request_options({"stream": False}, "query") == {}
    assert _checked_request_options({"stream": False}, "write") == {
        "stream": False
    }


@pytest.mark.parametrize("kind", ["query", "write"])
def test_no_options_give_an_empty_copy(kind: Any) -> None:
    """``None`` means no options."""
    assert _checked_request_options(None, kind) == {}
