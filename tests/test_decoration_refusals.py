"""A class that would lose part of what it declares is refused.

``@json_object`` gives a ``JSONObject`` subclass its fields. A class that is
not one would build and then fail with a ``TypeError`` about arguments and with
bare ``AttributeError`` for each field. A default in the class body is never
applied, so the field would raise ``AttributeError`` when the JSON lacks it,
and 1.0 has no defaults. A ``__setattr__()`` in the class body would be
replaced by the decorator's, so it would never run.
"""

from __future__ import annotations

from typing import Any, ClassVar

import pytest

from eazyrest import JSONObject, json_object


class Plain:
    """A class that forgot to derive from ``JSONObject``."""

    id: int
    name: str


def test_a_class_that_is_no_jsonobject_is_refused() -> None:
    """The error names the class and ``JSONObject``."""
    with pytest.raises(TypeError, match=r"Plain .*JSONObject") as caught:
        json_object(Plain)  # type: ignore[type-var]
    assert not isinstance(caught.value, AttributeError)


def test_a_class_that_is_no_jsonobject_is_refused_with_options() -> None:
    """The decorator with arguments refuses it too."""
    with pytest.raises(TypeError, match=r"Plain .*JSONObject"):
        json_object(pk="id")(Plain)  # type: ignore[type-var]


def test_an_object_that_is_no_class_is_refused() -> None:
    """A value that is no class is named by its representation."""
    with pytest.raises(TypeError, match="JSONObject"):
        json_object(7)  # type: ignore[call-overload]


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


def test_the_refusal_of_a_default_says_only_to_remove_it() -> None:
    """An optional field still raises when the JSON lacks it."""

    class Thing(JSONObject):
        id: int
        name: str | None = None

    with pytest.raises(TypeError) as caught:
        json_object(Thing)

    assert str(caught.value) == (
        "Field Thing.name has a default in the class body, which eazyrest "
        "does not apply, so reading the field when the JSON lacks it raises "
        "AttributeError. Remove the default"
    )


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
    thing = Thing(json={"id": 1})
    thing.id = 1
    with pytest.raises(AttributeError, match="zzz is no field of Thing"):
        thing.zzz = 2  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "method",
    [lambda self, name, value: None, object.__setattr__, None],
    ids=["a function", "object's", "None"],
)
def test_a_setattr_in_the_class_body_is_refused(method: Any) -> None:
    """The error names the class and the method, and the class is unchanged."""
    namespace = {
        "class_url": "/things/",
        "__annotations__": {"id": int, "name": str},
        "__setattr__": method,
    }
    model = type("Thing", (JSONObject,), namespace)
    before = dict(vars(model))

    with pytest.raises(TypeError) as caught:
        json_object(model)

    assert str(caught.value) == (
        "Thing defines __setattr__(), which @json_object would replace with "
        "its own, so it would never run. Define it on an undecorated base "
        "class of Thing instead, and call super().__setattr__() in it"
    )
    assert dict(vars(model)) == before


def test_an_undecorated_bases_setattr_sees_an_assignment() -> None:
    """The method that the refusal advises runs, through ``super()``."""
    seen: list[str] = []

    class Recording(JSONObject):
        def __setattr__(self, name: str, value: Any) -> None:
            seen.append(name)
            super().__setattr__(name, value)

    @json_object
    class Thing(Recording):
        class_url = "/things/"
        id: int
        name: str

    thing = Thing(json={"id": 1, "name": "a"}, write_mode="lazy")
    seen.clear()
    thing.name = "b"

    assert seen == ["name"]
    assert thing.name == "b"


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
