"""Tests of eazyrest's exception hierarchy."""

import pickle

import pytest

from eazyrest import (
    DoesNotExist,
    EazyrestError,
    MultipleObjectsReturned,
    UsageError,
)


@pytest.mark.parametrize(
    "error", [DoesNotExist("gone"), MultipleObjectsReturned("several")]
)
def test_errors_pickle(error: EazyrestError) -> None:
    """An exception reaches another process with its type and message."""
    copy = pickle.loads(pickle.dumps(error))

    assert isinstance(error, EazyrestError)
    assert type(copy) is type(error)
    assert str(copy) == str(error)
    assert vars(copy) == vars(error)


def test_usage_error_keeps_runtime_error() -> None:
    """A handler may catch a usage error through either base."""
    assert issubclass(UsageError, EazyrestError)
    assert issubclass(UsageError, RuntimeError)
