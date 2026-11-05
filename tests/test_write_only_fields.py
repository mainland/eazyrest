"""Write-only fields in declarations, model state, and HTTP writes."""

from __future__ import annotations

from eazyrest import API, JSONObject


class ModelBase(JSONObject):
    """Models served by the test API."""


ModelBase.register_api(API("https://example.com/v1/"))
