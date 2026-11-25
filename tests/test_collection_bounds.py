"""A hook's count of a collection's size is kept only if it is valid."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

import pytest

from eazyrest import (
    API,
    Client,
    JSONObject,
    Response,
    Results,
    follow_next_links,
    json_object,
)

BASE = "https://example.com/v1/"


@json_object
class Owner(JSONObject):
    """Related model that prefetch reads in bulk."""

    class_url = "/owners/"

    id: int

    @classmethod
    def bulk_get_by_pks(
        cls, pks: set[Any], *, api: Any, **kwargs: Any
    ) -> dict[Any, Owner]:
        """Read the owners with one request.

        Args:
            pks: Keys to read.
            api: The query's client.
            **kwargs: Context that later releases may pass.

        Returns:
            The owners by key.
        """
        return {
            item["id"]: cls(json=item, api=api)
            for item in api.json(api.get(cls.class_url))
        }


# Every model registers on one API, because a relation between models on
# different APIs has no API to load through.
_REGISTERED = API(BASE)
Owner.register_api(_REGISTERED)


def _declare(
    hook: Callable[..., Iterable[Any]] | None, name: str
) -> type[Any]:
    """Return a model whose collection is read through one hook."""
    namespace: dict[str, Any] = {
        "__annotations__": {"id": int, "owner": Owner},
        "class_url": f"/{name}/",
    }
    if hook is not None:
        namespace[hook.__name__] = classmethod(hook)
    model: type[Any] = json_object(type(name, (JSONObject,), namespace))
    model.register_api(_REGISTERED)
    return model


@pytest.mark.parametrize(
    ("given", "kept"),
    [(5, 5), (0, 0), (-1, None), ("5", None), (True, None), (5.0, None)],
    ids=["five", "zero", "-1", "'5'", "True", "5.0"],
)
class TestACountThatAHookReports:
    """A hook's count is a size only if it is a non-negative integer."""

    def test_filter_keeps_a_valid_count(
        self, requests_mock: Any, given: Any, kept: int | None
    ) -> None:
        """``filter().count`` is the count, or ``None`` for an invalid one."""

        def collection_items_from_response(
            cls: Any, resp: Response, *, api: Client, **kwargs: Any
        ) -> Results[Any]:
            return Results([], count=given)

        model = _declare(
            collection_items_from_response, "counted" + repr(given)
        )
        requests_mock.get(f"{BASE}counted{given!r}/", json={"results": []})

        assert model.filter().count == kept


@pytest.mark.parametrize(
    ("given", "kept"),
    [(5, 5), (0, 0), (-1, None), ("5", None), (True, None), (5.0, None)],
    ids=["five", "zero", "-1", "'5'", "True", "5.0"],
)
def test_the_page_helpers_keep_a_valid_count_of_the_payload(
    requests_mock: Any, given: Any, kept: int | None
) -> None:
    """The helpers read the payload's count by the one rule."""
    payload = {"results": [], "count": given}
    api = API(BASE)

    assert follow_next_links(api, payload).count == kept
