"""Single related fields with remapped or textual keys."""

from typing import Any

from rows import Tag, World, post


def test_assigning_a_textual_related_key(requests_mock: Any) -> None:
    """A string or a model with that key has the same PATCH body."""
    world = World(requests_mock)
    for value in ("new", Tag(slug="new")):
        obj = post()
        obj.tag = value  # type: ignore[assignment]
        assert world.body(obj.save, "PATCH") == {"tag": "new"}
