"""Tests of tuple classes that a field names."""

from typing import Any, NamedTuple

from eazyrest import (
    JSONObject,
    json_object,
)


class Annotated2D(NamedTuple):
    """``NamedTuple`` that annotates its fields."""

    x: int
    y: int


def _declare(hint: Any, **namespace: Any) -> Any:
    """Decorate a model with one field ``value`` of a type.

    Args:
        hint: Annotation of the field.
        **namespace: Attributes of the class, such as its conversions.

    Returns:
        The decorated class.
    """
    return json_object(
        type(
            "Located",
            (JSONObject,),
            {
                "__module__": __name__,
                "class_url": "/located/",
                "__annotations__": {"id": int, "value": hint},
                **namespace,
            },
        )
    )


def test_a_tuple_class_with_annotations_is_not_refused() -> None:
    """A ``NamedTuple`` reads and writes by its annotations."""
    model = _declare(Annotated2D)

    obj = model(json={"id": 1, "value": [1, 2]})

    assert obj.value == Annotated2D(1, 2)
