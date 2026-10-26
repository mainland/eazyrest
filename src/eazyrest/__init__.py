"""Public package exports for eazyrest."""

from ._errors import DoesNotExist, EazyrestError, MultipleObjectsReturned
from .api import API
from .eazyrest import (
    JSONObject,
    json_object,
)

__all__ = [
    "API",
    "DoesNotExist",
    "EazyrestError",
    "JSONObject",
    "MultipleObjectsReturned",
    "json_object",
]
