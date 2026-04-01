"""Single related fields with remapped or textual keys."""

from typing import Any

import pytest
from rows import Tag, World, post


def test_assigning_a_textual_related_key(requests_mock: Any) -> None:
    """A string or a model with that key has the same PATCH body."""
    world = World(requests_mock)
    for value in ("new", Tag(slug="new")):
        obj = post()
        obj.tag = value  # type: ignore[assignment]
        assert world.body(obj.save, "PATCH") == {"tag": "new"}


@pytest.mark.parametrize("value", [True, 1.0, "1"])
def test_reading_an_integer_relation_refuses_other_wire_types(
    value: Any, requests_mock: Any
) -> None:
    """A relation cannot name an integer-keyed model with another JSON type."""
    with pytest.raises(TypeError, match="The key must be a JSON int"):
        _ = post(owner=value).owner
    assert requests_mock.call_count == 0


def test_reading_a_text_relation_requires_text(requests_mock: Any) -> None:
    """A numeric-looking text key keeps its spelling."""
    assert post(tag="001").tag.pk == "001"
    with pytest.raises(TypeError, match="The key must be a JSON str"):
        _ = post(tag=1).tag
    assert requests_mock.call_count == 0
