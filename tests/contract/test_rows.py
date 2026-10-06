"""Run each row of the contract table as one test."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import requests_mock as requests_mock_module
from rows import ROWS, Row, World


@pytest.fixture
def world() -> Iterator[World]:
    """Serve the mocked API and record its requests."""
    with requests_mock_module.Mocker() as mocker:
        yield World(mocker)


@pytest.mark.parametrize("row", ROWS, ids=[r.id for r in ROWS])
def test_row(row: Row, world: World) -> None:
    """The input of the row has the outcome that the contract gives."""
    row.check(world)
