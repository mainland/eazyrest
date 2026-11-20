"""Single related fields with remapped or textual keys."""

from typing import Any

import pytest
from rows import PPost, Tag, World, hook_calls, post

from eazyrest import PrefetchNotSupported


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


@pytest.mark.parametrize("key", [True, 1.0, "1"])
def test_prefetch_checks_every_key_before_collecting_a_set(
    key: Any, requests_mock: Any
) -> None:
    """An invalid key must reach validation before a set can absorb it."""
    hook_calls.clear()
    requests_mock.get(
        "https://rows.example/pposts/",
        json=[{"id": 1, "owner": 1}, {"id": 2, "owner": key}],
    )
    with pytest.raises(TypeError, match="The key must be a JSON int"):
        list(PPost.filter(prefetch=["owner"]))
    assert hook_calls == []


def test_prefetch_checks_fields_before_querying(requests_mock: Any) -> None:
    """Invalid field names and missing bulk hooks send no request."""
    with pytest.raises(ValueError, match="not a JSON-backed field"):
        PPost.filter(prefetch=["missing"])
    with pytest.raises(ValueError, match="not a related-object field"):
        PPost.filter(prefetch=["id"])
    with pytest.raises(PrefetchNotSupported, match="does not implement"):
        type(post()).filter(prefetch=["owner"])
    assert requests_mock.call_count == 0
