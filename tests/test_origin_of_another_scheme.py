"""Only HTTP and HTTPS URLs have an origin."""

import pytest
import requests

from eazyrest import API


@pytest.mark.parametrize(
    "base",
    [
        "https://h.test/",
        "\xa0https://h.test/",
        chr(0x2003) + "https://h.test/",
    ],
    ids=["plain", "no-break space", "em space"],
)
def test_adapter_arguments_follow_the_scheme_that_requests_reads(
    base: str,
) -> None:
    """A base URL led by white space that requests strips keeps its retries."""
    api = API(base, max_retries=7)

    adapter = api.session.get_adapter("https://h.test/")
    assert isinstance(adapter, requests.adapters.HTTPAdapter)
    assert adapter.max_retries.total == 7


@pytest.mark.parametrize("base", ["h.test/v1", "http://", "https://:x/"])
def test_a_base_url_that_requests_cannot_prepare_is_refused(
    base: str,
) -> None:
    """The error is the one requests raises, and it quotes none of the URL."""
    with pytest.raises(requests.exceptions.RequestException) as raised:
        API(base)

    assert base not in str(raised.value)
