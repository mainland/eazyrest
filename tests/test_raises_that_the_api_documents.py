"""The exceptions that ``API`` documents are the ones it raises."""

from __future__ import annotations

import inspect

import pytest
from requests.exceptions import InvalidURL, MissingSchema

from eazyrest import API

BASE = "https://documented-raises.example/"

BASES = {
    "no scheme": ("example.com/v1/", MissingSchema),
    "bad": ("http://[x/", InvalidURL),
}


@pytest.mark.parametrize(("url", "error"), BASES.values(), ids=BASES)
def test_a_base_url_that_requests_cannot_prepare_raises_its_class(
    url: str, error: type[Exception]
) -> None:
    """The constructor raises the class that ``reset_session()`` raises."""
    with pytest.raises(error):
        API(url)
    api = API(BASE)
    api.base_url = url
    with pytest.raises(error):
        api.reset_session()


def test_the_constructor_documents_both_classes() -> None:
    """``Raises:`` names ``MissingSchema`` and ``InvalidURL``."""
    doc = inspect.getdoc(API.__init__) or ""
    assert "MissingSchema" in doc
    assert "InvalidURL" in doc
