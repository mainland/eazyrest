"""Tests of the client against a live Django REST Framework server.

These tests need Django and Django REST Framework, which the drf tox
environment installs. Other environments skip them. The server runs in a
thread on a local port, and the client sends real HTTP requests to it.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest

pytest.importorskip("django")
pytest.importorskip("rest_framework")
pytest.importorskip("django_filters")

from drf_settings import configure

configure()

from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.handlers.wsgi import WSGIHandler
from django.urls import include, path
from rest_framework import pagination, routers, serializers, viewsets
from test_docs import DRF, run_guide_example

from eazyrest import (
    API,
    APIError,
    DoesNotExist,
    JSONObject,
    NotFound,
    json_object,
)

# The server: serializers, views, and URLs in DRF's usual shapes.


class ContentTypeSerializer(serializers.ModelSerializer):
    """Content type, which permissions relate to."""

    class Meta:
        """Model and fields."""

        model = ContentType
        fields = ("id", "app_label", "model")


class PermissionSerializer(serializers.ModelSerializer):
    """Permission whose content type is read nested and written by key."""

    content_type = ContentTypeSerializer(read_only=True)
    content_type_id = serializers.PrimaryKeyRelatedField(
        source="content_type",
        queryset=ContentType.objects.all(),
        write_only=True,
    )

    class Meta:
        """Model and fields."""

        model = Permission
        fields = ("id", "name", "codename", "content_type", "content_type_id")


class Pages(pagination.PageNumberPagination):
    """Small pages, so that collections span several."""

    page_size = 5


class PermissionViewSet(viewsets.ModelViewSet):
    """Permissions, paginated."""

    queryset = Permission.objects.order_by("id")
    serializer_class = PermissionSerializer
    pagination_class = Pages


# The same list view for content types.
ContentTypeViewSet = run_guide_example(
    "queryset = queryset.filter(pk__in=ids)",
    doc=DRF,
    User=ContentType,
    UserSerializer=ContentTypeSerializer,
)["UserViewSet"]


router = routers.DefaultRouter()
router.register("contenttypes", ContentTypeViewSet, basename="contenttype")
router.register("permissions", PermissionViewSet, basename="permission")
urlpatterns = [
    path("", include(router.urls)),
]


class QuietHandler(WSGIRequestHandler):
    """Request handler that does not log each request."""

    def log_message(self, format: str, *args: Any) -> None:
        """Discard the log line."""


@pytest.fixture(scope="module")
def api() -> Iterator[API]:
    """Serve the views on a local port, and register a client for them.

    Yields:
        Client for the server.
    """
    server = make_server(
        "127.0.0.1", 0, WSGIHandler(), handler_class=QuietHandler
    )
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    )
    thread.start()
    client = API(f"http://127.0.0.1:{server.server_port}/")
    DRFBase.register_api(client)
    yield client
    server.shutdown()
    server.server_close()


# The client: models in the shapes that the DRF guide recommends.


class DRFBase(JSONObject):
    """Base model, which reads every page of a DRF collection by default."""


@json_object
class ContentTypeModel(DRFBase):
    """Content type."""

    class_url = "/contenttypes/"

    id: int
    app_label: str
    model: str


@json_object(write_map={"content_type": "content_type_id"})
class PermissionModel(DRFBase):
    """Permission whose content type is read nested and written by key."""

    class_url = "/permissions/"

    id: int
    name: str
    codename: str
    content_type: ContentTypeModel


def _content_types() -> tuple[int, int]:
    """Return the keys of two content types.

    Returns:
        The keys of the group and user content types.
    """
    return (
        ContentType.objects.get_for_model(Group).pk,
        ContentType.objects.get_for_model(User).pk,
    )


def test_count_reports_the_whole_collection(api: API) -> None:
    """``filter()`` reports DRF's count and reads every page."""
    permissions = PermissionModel.filter()

    assert permissions.count == Permission.objects.count()
    assert permissions.count is not None
    assert permissions.count > Pages.page_size
    assert len(list(permissions)) == permissions.count


def test_write_map_writes_the_key_and_reads_the_nested_object(
    api: API,
) -> None:
    """A nested relation is written as ``content_type_id``."""
    group_type, user_type = _content_types()
    permission = PermissionModel.create(
        name="Can test",
        codename="can_test",
        content_type=ContentTypeModel(id=group_type),
    )
    assert permission.content_type.model == "group"

    permission.content_type = ContentTypeModel(id=user_type)
    permission.save()

    assert permission.content_type.model == "user"
    assert (
        Permission.objects.get(pk=permission.id).content_type_id == user_type
    )

    permission.name = "Can test fully"
    permission.save(full=True)

    assert Permission.objects.get(pk=permission.id).name == "Can test fully"


def test_validation_errors_and_missing_objects(api: API) -> None:
    """DRF's error bodies arrive as ``APIError.data``."""
    with pytest.raises(APIError) as info:
        PermissionModel.create(name="No codename")

    assert isinstance(info.value.data, dict)
    assert set(info.value.data) == {"codename", "content_type_id"}
    assert "codename" in str(info.value)

    with pytest.raises(DoesNotExist) as missing:
        _ = PermissionModel(id=999_999).name

    assert isinstance(missing.value, NotFound)


def test_get_page_navigates_a_drf_page_number_collection(api: API) -> None:
    """Pages of a DRF collection link both ways, and end at both ends."""
    total = Permission.objects.count()

    first = PermissionModel.get_page()

    assert first.count == total
    assert len(first) == 5
    assert first.previous_page() is None
    second = first.next_page()
    assert second is not None
    assert {p.pk for p in second}.isdisjoint({p.pk for p in first})
    back = second.previous_page()
    assert back is not None
    assert [p.pk for p in back] == [p.pk for p in first]

    page = first
    seen = [p.pk for p in page]
    while (following := page.next_page()) is not None:
        page = following
        seen.extend(p.pk for p in page)
    assert page.next_url is None
    assert seen == sorted(Permission.objects.values_list("pk", flat=True))
