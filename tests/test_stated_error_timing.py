"""When and with what error each refusal that the guide states is raised."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from typing_extensions import TypedDict

from eazyrest import FieldConversionError, JSONObject, json_object

if TYPE_CHECKING:
    from nowhere import NotDefined  # type: ignore[import-not-found]


class Plain:
    """A class that nothing converts."""


class Holds(TypedDict):
    """A structure whose member is a class that nothing converts."""

    member: Plain


class Keys(TypedDict):
    """A structure whose member is a mapping with keys that are no text."""

    member: dict[int, str]


class Names(TypedDict):
    """A structure whose member names what is not defined yet."""

    member: NotDefined


def declare(annotation: Any) -> Any:
    """Decorate a model with a field of the given annotation."""
    model: Any = type(
        "Holder",
        (JSONObject,),
        {
            "class_url": "/holders/",
            "__annotations__": {"id": int, "value": annotation},
        },
    )
    return json_object(model)


def test_a_member_that_nothing_converts_is_refused_at_decoration() -> None:
    """A member that is a class with no conversion stops the class."""
    with pytest.raises(TypeError, match=r"Holder\.value"):
        declare(Holds)


@pytest.mark.parametrize("annotation", [Keys, Names], ids=["keys", "name"])
def test_another_member_is_refused_at_first_use(annotation: Any) -> None:
    """The class decorates, and reading the field raises."""
    holder = declare(annotation)(json={"id": 1, "value": {"member": {}}})
    with pytest.raises(FieldConversionError, match=r"Holder\.value"):
        _ = holder.value
