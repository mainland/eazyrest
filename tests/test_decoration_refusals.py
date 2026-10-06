"""A default in the class body is refused."""

from __future__ import annotations

from typing import Any, ClassVar

import pytest

from eazyrest import JSONObject, json_object

DEFAULTS: dict[str, Any] = {
    "a string": "anonymous",
    "None": None,
    "an empty list": [],
    "a number": 0,
}


@pytest.mark.parametrize("default", DEFAULTS.values(), ids=DEFAULTS.keys())
def test_a_default_in_the_class_body_is_refused(default: Any) -> None:
    """The error names the class and the field."""
    namespace = {
        "class_url": "/things/",
        "__annotations__": {"id": int, "name": Any},
        "name": default,
    }
    with pytest.raises(TypeError, match=r"Thing\.name .*default") as caught:
        json_object(type("Thing", (JSONObject,), namespace))
    assert not isinstance(caught.value, AttributeError)


def test_a_default_in_a_subclass_is_refused() -> None:
    """A subclass that declares a field with a default is refused too."""

    @json_object
    class Base(JSONObject):
        """A model without defaults."""

        class_url = "/bases/"
        id: int

    namespace = {"__annotations__": {"name": Any}, "name": "x"}
    with pytest.raises(TypeError, match=r"Child\.name .*default"):
        json_object(type("Child", (Base,), namespace))


def test_the_other_class_attributes_are_taken() -> None:
    """A ``ClassVar``, a method, and an excluded annotation hold no field."""

    @json_object(exclude={"skipped"})
    class Thing(JSONObject):
        """A model with class attributes that are not fields."""

        class_url = "/things/"
        id: int
        label: ClassVar[str] = "thing"
        skipped: int = 3

        def shout(self) -> str:
            """Return the label."""
            return self.label.upper()

    assert Thing(id=1).shout() == "THING"


def test_decorating_a_class_again_is_taken() -> None:
    """A class whose fields are descriptors already holds no default."""

    @json_object
    class Thing(JSONObject):
        """A decorated model."""

        class_url = "/things/"
        id: int

    assert json_object(Thing) is Thing


def test_refusing_a_default_preserves_the_declaration() -> None:
    """The same class can be retried after the caller removes its default."""

    class Thing(JSONObject):
        id: int
        name: str = "guest"

    for _ in range(2):
        with pytest.raises(TypeError, match=r"Thing\.name .*default"):
            json_object(Thing)
        assert vars(Thing)["name"] == "guest"
        assert "id" not in vars(Thing)
        assert "_pk" not in vars(Thing)
        assert "_pk_json_field" not in vars(Thing)
        assert "_json_fields" not in vars(Thing)

    del Thing.name
    model = json_object(Thing)
    assert model(json={"id": 1, "name": "Ada"}).name == "Ada"
