"""Regression tests for fixed defects."""

from __future__ import annotations

from typing import Any

import pytest

from eazyrest import (
    API,
    Client,
    JSONObject,
    Response,
    ResponseShapeError,
    UsageError,
    follow_next_links,
    json_object,
)


class MockedBase(JSONObject):
    """Models served by the mocked API."""


MockedBase.register_api(API("https://mocked.example/"))


@json_object
class MockedUser(MockedBase):
    """Related resource with explicit bulk lookup support."""

    class_url = "/users/"

    id: int
    name: str

    @classmethod
    def bulk_get_by_pks(
        cls, pks: set[Any], *, api: Client | None = None, **kwargs: Any
    ) -> dict[Any, MockedUser]:
        """Return loaded users for the requested keys.

        Args:
            pks: Keys to load.
            api: Query API override.

        Returns:
            Users keyed by their primary keys.
        """
        return {pk: cls(json={"id": pk, "name": "Ada"}, api=api) for pk in pks}


@json_object(write_only={"password"}, write_map={"owner": "owner_id"})
class MockedDoc(MockedBase):
    """Resource combining the new write and relation features."""

    class_url = "/docs/"

    id: int
    title: str
    body: str
    tags: list[str]
    owner: MockedUser
    password: str


def test_query_rejects_colliding_read_names(requests_mock: Any) -> None:
    """A raw alias must not replace a converted query constraint."""

    @json_object(field_map={"owner": "owner_id"})
    class Mapped(MockedDoc):
        owner: MockedUser

    with pytest.raises(
        ValueError, match=r"owner and owner_id .* send owner_id"
    ):
        Mapped.filter(owner=MockedUser(id=2), owner_id=3)

    assert not requests_mock.called


def test_non_field_queries_encode_model_keys(requests_mock: Any) -> None:
    """Lookup syntax must not send a model's display representation."""
    query = requests_mock.get("https://mocked.example/docs/", json=[])

    list(MockedDoc.filter(owner__in=[MockedUser(id=2), MockedUser(id=3)]))

    assert query.last_request.qs == {"owner__in": ["2,3"]}


@pytest.mark.parametrize("prefetch", [None, "owner"])
@pytest.mark.parametrize("item", [1, "ab", [["id", 1]]])
def test_collection_items_must_be_objects(
    requests_mock: Any, prefetch: str | None, item: Any
) -> None:
    """A collection cannot coerce a scalar or pairs into a resource.

    Args:
        prefetch: Whether to prefetch a related field.
        item: Malformed collection member.
    """
    requests_mock.get("https://mocked.example/docs/", json=[item])

    with pytest.raises(ResponseShapeError):
        list(MockedDoc.filter(prefetch=prefetch))


class PagedMockedBase(MockedBase):
    """Models whose collection hook reads DRF pages from the response."""

    @classmethod
    def collection_items_from_response(
        cls, resp: Response, *, api: Client, **kwargs: Any
    ) -> Any:
        """Read every page, resolving links against the response's URL.

        Args:
            resp: Response for the collection's first page.
            api: The query's client.

        Returns:
            An iterator over the items of every page, with their count.
        """
        return follow_next_links(api, api.json(resp), url=resp.url)


@json_object
class PagedDoc(PagedMockedBase):
    """Paginated resource with a prefetchable relation."""

    class_url = "/paged-docs/"
    prefetch_batch_size = 2

    id: int
    owner: MockedUser


def test_count_survives_hooks_cross_page_prefetch_and_api(
    requests_mock: Any,
) -> None:
    """``count``, a response hook, prefetch, and ``api=`` work together."""
    tenant = API("https://tenant.example/")
    requests_mock.get(
        "https://tenant.example/paged-docs/",
        json={
            "count": 3,
            "next": "?page=2",
            "results": [{"id": 1, "owner": 10}],
        },
    )
    requests_mock.get(
        "https://tenant.example/paged-docs/?page=2",
        json={
            "count": 3,
            "next": None,
            "results": [{"id": 2, "owner": 20}, {"id": 3, "owner": 10}],
        },
    )

    docs = PagedDoc.filter(prefetch="owner", api=tenant)

    assert docs.count == 3
    loaded = list(docs)
    assert [doc.id for doc in loaded] == [1, 2, 3]
    assert [doc.owner.pk for doc in loaded] == [10, 20, 10]
    assert all(doc.api is tenant and doc.owner.api is tenant for doc in loaded)
    assert requests_mock.call_count == 2
    assert {r.hostname for r in requests_mock.request_history} == {
        "tenant.example"
    }


def test_api_descriptor_resolves_without_an_owner_class() -> None:
    """The descriptor falls back to the instance's class, or refuses."""

    class Model(JSONObject):
        pass

    Model.register_api(API("https://example.com/"))
    descriptor = vars(JSONObject)["api"]
    obj = Model(json={})

    assert descriptor.__get__(obj, None) is Model.api
    with pytest.raises(UsageError, match="owner class"):
        descriptor.__get__(None, None)


def test_single_collection_item_cannot_share_a_raw_key(
    requests_mock: Any,
) -> None:
    """A one-item collection query and a raw key cannot both send ``t``."""

    @json_object(field_map={"tags": "t"})
    class Tagged(MockedBase):
        class_url = "/tagged/"

        id: int
        tags: list[str]

    with pytest.raises(ValueError, match=r"tags and t .* send t"):
        Tagged.filter(tags="a", t="b")

    assert not requests_mock.called


def test_non_field_lookup_encodes_a_single_model_key(
    requests_mock: Any,
) -> None:
    """A model instance as a lookup value is sent as its primary key."""
    query = requests_mock.get("https://mocked.example/docs/", json=[])

    list(MockedDoc.filter(owner__exact=MockedUser(id=2)))

    assert query.last_request.qs == {"owner__exact": ["2"]}
