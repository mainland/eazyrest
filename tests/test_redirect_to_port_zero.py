"""Reading an HTTP origin preserves port zero."""

from typing import Any

from eazyrest._urls import _ServerURL


def test_the_origin_of_a_url_that_names_port_zero_has_port_zero() -> None:
    """Both readings of a URL keep the port that preparing it drops."""
    zero: Any = _ServerURL.from_prepared(
        "http://a.test/z", sent="http://a.test:0/z"
    )
    assert zero.origin == ("http", "a.test", 0)
    plain: Any = _ServerURL.from_prepared("http://a.test/z")
    assert plain.origin == ("http", "a.test", 80)
