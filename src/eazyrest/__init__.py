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
    FieldConversionError,
    JSONObject,
    json_object,
)
from .write_mode import WriteMode

__all__ = [
    "API",
    "DoesNotExist",
    "EazyrestError",
    "FieldConversionError",
    "JSONObject",
    "MultipleObjectsReturned",
    "PrefetchNotSupported",
    "UsageError",
    "WriteMode",
    "json_object",
]
