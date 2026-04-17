"""An enum member whose value is ``None`` is refused at decoration."""

from __future__ import annotations

import enum
from typing import Any

import pytest

from eazyrest import JSONObject, json_object


class Status(enum.Enum):
    """An enum with a member that stands for no value."""

    UNKNOWN = None
    OPEN = "open"


class Plain(enum.Enum):
    """An enum without such a member."""

    OPEN = "open"


def declare(annotation: Any, **namespace: Any) -> Any:
    """Decorate a model with a field of the given annotation."""
    model: Any = type(
        "Ticket",
        (JSONObject,),
        {
            "__annotations__": {"id": int, "status": annotation},
            "class_url": "/tickets/",
            **namespace,
        },
    )
    return json_object(model)


@pytest.mark.parametrize(
    "annotation",
    [
        Status,
        Status | None,
        list[Status],
    ],
    ids=["plain", "optional", "list"],
)
def test_the_member_is_refused_naming_the_field_and_the_member(
    annotation: Any,
) -> None:
    """The error says which member and that no field would read it."""
    with pytest.raises(TypeError, match=r"Ticket\.status") as caught:
        declare(annotation)
    message = str(caught.value)
    assert "UNKNOWN" in message
    assert "Status" in message


def test_an_enum_without_the_member_is_admitted() -> None:
    """The refusal is for the member, not for enums."""
    declare(Plain)
    declare(Plain | None)
