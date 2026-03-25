"""Tests for the HTTP API client wrapper."""

from __future__ import annotations

from typing import cast

import requests

from eazyrest import API


def test_api_mounts_adapter_with_retries() -> None:
    """Extra keyword arguments configure the base URL's adapter."""
    api = API("https://example.com/", max_retries=3)

    adapter = cast(
        requests.adapters.HTTPAdapter,
        api.session.get_adapter("https://example.com/users/"),
    )
    assert adapter.max_retries.total == 3
