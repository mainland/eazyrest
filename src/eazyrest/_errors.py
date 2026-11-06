"""Exceptions that eazyrest raises for its own policies."""

import requests


class EazyrestError(Exception):
    """Base class of the exceptions that eazyrest defines."""


class DoesNotExist(EazyrestError):
    """Raised when no object matches a query that expects one result."""


class MultipleObjectsReturned(EazyrestError):
    """Raised when a query expected one object but got multiple results."""


class UsageError(EazyrestError, RuntimeError):
    """Raised when eazyrest is used in a way it does not support."""


class PrefetchNotSupported(EazyrestError):
    """Raised when a related model does not support bulk lookup."""


class RedirectError(EazyrestError, requests.HTTPError):
    """A write returned a 3xx response, available as ``response``."""
