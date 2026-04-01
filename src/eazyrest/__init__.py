"""Public package exports for eazyrest."""

from ._errors import (
    DoesNotExist,
    EazyrestError,
    MultipleObjectsReturned,
    PrefetchNotSupported,
    UsageError,
)
from .api import API
from .eazyrest import (
    JSONObject,
    json_object,
)
from .write_mode import WriteMode

__all__ = [
    "API",
    "DoesNotExist",
    "EazyrestError",
    "JSONObject",
    "MultipleObjectsReturned",
    "PrefetchNotSupported",
    "UsageError",
    "WriteMode",
    "json_object",
]
