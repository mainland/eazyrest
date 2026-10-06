"""Single related fields with remapped or textual keys."""

from typing import Any

from rows import Tag, World, post


def test_related_primary_key_uses_attribute_name(requests_mock: Any) -> None:
    """A model's key field may use a different name on the wire."""
    world = World(requests_mock)
    world.mocker.get(
        "https://rows.example/users/5/", json={"ID": 5, "name": "Ada"}
    )
    user = post(owner=5).owner
    assert user is not None
    assert user.pk == 5
    assert world.count == 0
    assert user.name == "Ada"
    assert world.count == 1


def test_assigning_a_textual_related_key(requests_mock: Any) -> None:
    """A string or a model with that key has the same PATCH body."""
    world = World(requests_mock)
    for value in ("new", Tag(slug="new")):
        obj = post()
        obj.tag = value  # type: ignore[assignment]
        assert world.body(obj.save, "PATCH") == {"tag": "new"}
