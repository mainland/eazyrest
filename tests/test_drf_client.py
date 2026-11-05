"""Tests of the client against a live Django REST Framework server.

These tests need Django and Django REST Framework, which the drf tox
environment installs. Other environments skip them. The server runs in a
thread on a local port, and the client sends real HTTP requests to it.
"""

from __future__ import annotations

import datetime
import decimal
import threading
from collections.abc import Iterator
from typing import Any, ClassVar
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
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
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


class UserSerializer(serializers.ModelSerializer):
    """User whose password is write-only."""

    password = serializers.CharField(write_only=True)

    class Meta:
        """Model and fields."""

        model = User
        fields = ("id", "username", "password")

    def create(self, validated_data: dict[str, Any]) -> User:
        """Create a user, hashing the password."""
        return User.objects.create_user(**validated_data)

    def update(self, instance: User, validated_data: dict[str, Any]) -> User:
        """Update a user, hashing a new password."""
        password = validated_data.pop("password", None)
        if password is not None:
            instance.set_password(password)
        return super().update(instance, validated_data)


class Pages(pagination.PageNumberPagination):
    """Small pages, so that collections span several."""

    page_size = 5


class PermissionViewSet(viewsets.ModelViewSet):
    """Permissions, paginated."""

    queryset = Permission.objects.order_by("id")
    serializer_class = PermissionSerializer
    pagination_class = Pages


class UserViewSet(viewsets.ModelViewSet):
    """Users."""

    queryset = User.objects.order_by("id")
    serializer_class = UserSerializer


class UploadSerializer(serializers.Serializer):
    """Writable upload fields, including DRF's file validation."""

    name = serializers.CharField()
    public = serializers.CharField()
    image = serializers.FileField(required=False)


class UploadView(APIView):
    """Accept a multipart upload and describe what arrived."""

    parser_classes = (JSONParser, MultiPartParser)
    stored: ClassVar[dict[str, Any]] = {}

    def get(self, request: Request) -> Response:
        """Return the stored upload's fields."""
        return Response(self.stored)

    def post(self, request: Request) -> Response:
        """Describe the uploaded file and form fields."""
        return self._write(request, partial=False, status=201)

    def put(self, request: Request) -> Response:
        """Replace writable values, preserving a file when none is sent."""
        return self._write(request, partial=False)

    def patch(self, request: Request) -> Response:
        """Update supplied values, including explicit file uploads."""
        return self._write(request, partial=True)

    def _write(
        self, request: Request, *, partial: bool, status: int = 200
    ) -> Response:
        """Validate and store a write's fields.

        Args:
            request: JSON or multipart request.
            partial: Whether missing ordinary fields are accepted.
            status: Response status.

        Returns:
            The stored representation with its file URL.
        """
        serializer = UploadSerializer(data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        upload = values.pop("image", None)
        payload = {**self.stored, "id": 1, **values}
        if upload is not None:
            payload.update(image=f"/media/{upload.name}", size=upload.size)
        type(self).stored = payload
        return Response(payload, status=status)


class PriceSerializer(serializers.Serializer):
    """A price and an opening time, as DRF's decimal and time fields."""

    amount = serializers.DecimalField(max_digits=8, decimal_places=2)
    opens = serializers.TimeField()


class PriceView(APIView):
    """Validate a price and return it as DRF represents it."""

    stored: ClassVar[dict[str, Any]] = {}

    def post(self, request: Request) -> Response:
        """Create the price."""
        return self._write(request, partial=False, status=201)

    def patch(self, request: Request) -> Response:
        """Update the supplied values."""
        return self._write(request, partial=True)

    def _write(
        self, request: Request, *, partial: bool, status: int = 200
    ) -> Response:
        """Validate, store, and represent a write's values.

        Args:
            request: JSON request.
            partial: Whether missing values are accepted.
            status: Response status.

        Returns:
            The stored price, with its decimal as a string.
        """
        serializer = PriceSerializer(data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        values = {**self.stored, **serializer.validated_data}
        type(self).stored = values
        return Response(
            {"id": 1, **PriceSerializer(values).data}, status=status
        )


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
router.register("users", UserViewSet, basename="user")
urlpatterns = [
    path("uploads/", UploadView.as_view()),
    path("uploads/1/", UploadView.as_view()),
    path("prices/", PriceView.as_view()),
    path("prices/1/", PriceView.as_view()),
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


@json_object(write_only={"password"})
class UserModel(DRFBase):
    """User whose password is write-only."""

    class_url = "/users/"

    id: int
    username: str
    password: str


@json_object(read_only={"id", "image", "size"})
class UploadModel(DRFBase):
    """Upload whose file field reads as a URL."""

    class_url = "/uploads/"

    id: int
    name: str
    public: str
    image: str
    size: int


@json_object
class PriceModel(DRFBase):
    """Price whose decimal and time convert as DRF writes them."""

    class_url = "/prices/"

    id: int
    amount: decimal.Decimal
    opens: datetime.time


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


def test_write_only_password_is_set_but_never_read(api: API) -> None:
    """A write-only password reaches the server and is not kept."""
    user = UserModel.create(username="ada", password="first-password")

    assert User.objects.get(pk=user.id).check_password("first-password")
    assert "password" not in user.json

    user.password = "second-password"
    user.save()

    assert User.objects.get(pk=user.id).check_password("second-password")
    with pytest.raises(AttributeError, match="write-only"):
        _ = user.password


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


def test_decimal_and_time_fields_match_drf(api: API) -> None:
    """Decimals and times are written as DRF reads them, and read back."""
    price = PriceModel.create(
        amount=decimal.Decimal("12.3"), opens=datetime.time(9, 30)
    )

    assert price.json["amount"] == "12.30"
    assert str(price.amount) == "12.30"
    assert price.opens == datetime.time(9, 30)

    price.amount = decimal.Decimal("1E+2")
    price.opens = datetime.time(17, 0, 30)
    price.save()

    assert price.json == {"id": 1, "amount": "100.00", "opens": "17:00:30"}
    assert price.amount == decimal.Decimal("100.00")


def test_upload_sends_multipart(api: API) -> None:
    """``create(files=...)`` uploads through DRF's multipart parser."""
    upload = UploadModel.create(
        name="avatar",
        public="true",
        files={"image": ("me.txt", b"hello")},
    )

    assert upload.image == "/media/me.txt"
    assert upload.size == 5
    assert upload.name == "avatar"

    upload.name = "renamed"
    upload.save(full=True)

    assert upload.name == "renamed"
    assert upload.image == "/media/me.txt"

    upload.save(files={"image": ("new.txt", b"replacement")})

    assert upload.image == "/media/new.txt"
    assert upload.size == len(b"replacement")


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
