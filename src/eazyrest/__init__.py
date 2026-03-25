"""Public package exports for eazyrest."""

from ._errors import (
    DoesNotExist,
    EazyrestError,
    MultipleObjectsReturned,
    UsageError,
)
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
    "UsageError",
    "json_object",
]
