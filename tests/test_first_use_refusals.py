"""Tests of the refusals that wait for a model's first use.

An undecorated subclass of a decorated model that sets conversions is refused
when it is first used, since the fields that it inherits were checked against
another table. Each operation that uses the class raises ``TypeError`` naming
it.
"""

from typing import Any, ClassVar, NewType

from eazyrest import (
    Conversion,
    JSONObject,
    json_object,
)

_Code = NewType("_Code", str)
"""String type that a subclass's conversions may convert."""

_CODE_CONVERSION = Conversion(
    decode=lambda value, _: _Code(value), encode=lambda value, _: str(value)
)


def test_a_conversions_mixin_without_a_decorated_ancestor_is_not_refused() -> (
    None
):
    """Only a class that inherits decorated fields can contradict them."""

    class Mixin(JSONObject):
        """Base class that sets conversions, as a model's base class does."""

        conversions: ClassVar[dict[Any, Conversion]] = {
            _Code: _CODE_CONVERSION
        }

    @json_object
    class Child(Mixin):
        """Decorated model of the base class."""

        class_url = "/children/"

        id: int
        code: _Code

    assert Child(json={"id": 1, "code": "a"}).code == "a"
