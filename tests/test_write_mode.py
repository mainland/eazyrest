"""Write modes for direct assignments and related objects."""

from typing import Any, cast

import pytest
import requests
from requests_mock import ANY as requests_mock_ANY

from eazyrest import API, JSONObject, RedirectError, WriteMode, json_object

api = API("https://example.com/v1/")


@json_object
class User(JSONObject):
    """A user with a writable name."""

    class_url = "/users/"
    id: int
    name: str


@json_object(field_map={"user": "userId"})
class Todo(JSONObject):
    """A task with a related user."""

    class_url = "/todos/"
    id: int
    user: User
    title: str
    completed: bool


User.register_api(api)
Todo.register_api(api)


def test_lazy_write_mode_batches_updates_until_save(
    requests_mock: Any,
) -> None:
    """Lazy mode should queue changes and send them on ``save()``."""
    requests_mock.get(
        "https://example.com/v1/todos/1/",
        json={"id": 1, "userId": 2, "title": "old", "completed": False},
    )
    patch = requests_mock.patch(
        "https://example.com/v1/todos/1/",
        json={"id": 1, "userId": 3, "title": "new", "completed": False},
    )

    todo = Todo(id=1)
    todo.title = "new"
    todo.user = User(id=3)

    assert patch.call_count == 0
    assert todo.title == "new"
    assert todo.user.pk == 3

    todo.save()

    assert patch.called
    assert patch.last_request.json() == {"title": "new", "userId": 3}


def test_refresh_discards_pending_updates_and_reloads(
    requests_mock: Any,
) -> None:
    """``refresh()`` should drop unsaved changes and reload server state."""
    requests_mock.get(
        "https://example.com/v1/todos/1/",
        [
            {
                "json": {
                    "id": 1,
                    "userId": 2,
                    "title": "old",
                    "completed": False,
                }
            },
            {
                "json": {
                    "id": 1,
                    "userId": 2,
                    "title": "server",
                    "completed": False,
                }
            },
        ],
    )

    todo = Todo(id=1)
    assert todo.title == "old"

    todo.title = "local"
    todo.refresh()

    assert todo.title == "server"


def test_eager_write_mode_patches_immediately(requests_mock: Any) -> None:
    """Eager mode should PATCH as soon as a field changes."""
    requests_mock.get(
        "https://example.com/v1/todos/1/",
        json={"id": 1, "userId": 2, "title": "old", "completed": False},
    )
    patch = requests_mock.patch(
        "https://example.com/v1/todos/1/",
        json={"id": 1, "userId": 2, "title": "new", "completed": False},
    )

    todo = Todo(id=1, write_mode="eager")
    todo.title = "new"

    assert patch.called
    assert patch.last_request.json() == {"title": "new"}


def test_api_default_write_mode_is_used_for_new_objects(
    requests_mock: Any,
) -> None:
    """Objects should inherit eager writes from their API by default."""
    api = API("https://example.com/v2/", default_write_mode="eager")

    @json_object
    class EagerTodo(JSONObject):
        """Model bound to an API with eager writes by default."""

        class_url = "/todos/"

        id: int
        title: str

    EagerTodo.register_api(api)

    requests_mock.get(
        "https://example.com/v2/todos/1/",
        json={"id": 1, "title": "old"},
    )
    patch = requests_mock.patch(
        "https://example.com/v2/todos/1/",
        json={"id": 1, "title": "new"},
    )

    todo = EagerTodo(id=1)
    todo.title = "new"

    assert patch.called
    assert patch.last_request.json() == {"title": "new"}


def test_object_write_mode_overrides_api_default(
    requests_mock: Any,
) -> None:
    """Per-object write mode should take precedence over the API default."""
    api = API("https://example.com/v3/", default_write_mode="eager")

    @json_object
    class OverrideTodo(JSONObject):
        """Model used to verify object-level write-mode overrides."""

        class_url = "/todos/"

        id: int
        title: str

    OverrideTodo.register_api(api)

    requests_mock.get(
        "https://example.com/v3/todos/1/",
        json={"id": 1, "title": "old"},
    )
    patch = requests_mock.patch(
        "https://example.com/v3/todos/1/",
        json={"id": 1, "title": "new"},
    )

    todo = OverrideTodo(id=1, write_mode="lazy")
    todo.title = "new"

    assert patch.call_count == 0
    todo.save()
    assert patch.called
    assert patch.last_request.json() == {"title": "new"}


def test_invalid_write_mode_raises_value_error() -> None:
    """Unsupported write modes should be rejected."""
    with pytest.raises(ValueError, match="Unsupported write mode"):
        Todo(id=1, write_mode=cast(Any, "later"))


def test_switching_to_eager_flushes_pending_lazy_changes(
    requests_mock: Any,
) -> None:
    """Pending lazy changes should be included in the next eager write."""
    requests_mock.get(
        "https://example.com/v1/todos/1/",
        json={"id": 1, "userId": 2, "title": "old", "completed": False},
    )
    patch = requests_mock.patch(
        "https://example.com/v1/todos/1/",
        json={"id": 1, "userId": 2, "title": "new", "completed": True},
    )

    todo = Todo(id=1)
    todo.title = "new"
    todo.set_write_mode("eager")
    todo.completed = True

    assert patch.called
    assert patch.last_request.json() == {"title": "new", "completed": True}


@pytest.mark.parametrize("write_mode", ["lazy", "eager"])
def test_constructor_field_arguments_are_assignments(
    requests_mock: Any, write_mode: WriteMode
) -> None:
    """Fields other than the key are assigned after the key is set.

    Args:
        write_mode: Write mode of the user.
    """
    get = requests_mock.get(
        "https://example.com/v1/users/1/", json={"id": 1, "name": "Ada"}
    )
    patch = requests_mock.patch(
        "https://example.com/v1/users/1/", json={"id": 1, "name": "Grace"}
    )

    user = User(id=1, name="Grace", write_mode=write_mode)

    assert get.call_count == 1
    assert patch.call_count == (1 if write_mode == "eager" else 0)
    user.save()
    assert patch.last_request.json() == {"name": "Grace"}


def test_reassigning_an_unsent_value_in_eager_mode_retries_the_write(
    requests_mock: Any,
) -> None:
    """Failed writes leave the pending value available for a retry."""
    url = "https://example.com/v1/users/1/"
    patch = requests_mock.patch(
        url, [{"status_code": 503}, {"json": {"id": 1, "name": "Grace"}}]
    )
    user = User(json={"id": 1, "name": "Ada"})
    user.name = "Grace"
    user.set_write_mode("eager")
    with pytest.raises(requests.HTTPError):
        user.name = "Grace"
    assert user.name == "Grace"
    user.name = "Grace"
    user.save()
    assert patch.call_count == 2
    assert patch.last_request.json() == {"name": "Grace"}


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("write_mode", ["lazy", "eager"])
def test_redirected_save_keeps_pending_updates(
    requests_mock: Any, status: int, write_mode: WriteMode
) -> None:
    """A PATCH that a redirect answers is not saved.

    The redirect is not followed, as for Django's ``APPEND_SLASH`` redirect of
    a URL without its trailing slash. A lazy update stays pending, and an eager
    assignment does not take effect.

    Args:
        status: Redirect status code that the server returns.
        write_mode: Write mode of the object.
    """
    requests_mock.patch(
        "https://example.com/v1/todos/1/",
        status_code=status,
        headers={"Location": "https://example.com/v1/todos/1/moved/"},
    )
    moved = requests_mock.register_uri(
        requests_mock_ANY,
        "https://example.com/v1/todos/1/moved/",
        json={"id": 1, "userId": 2, "title": "old", "completed": False},
    )
    todo = Todo(
        json={"id": 1, "userId": 2, "title": "old", "completed": False},
        write_mode=write_mode,
    )

    def update() -> None:
        todo.title = "new"
        todo.save()

    with pytest.raises(RedirectError, match=f"answered with status {status}"):
        update()

    assert not moved.called
    if write_mode == "lazy":
        assert todo.title == "new"
        assert todo._pending_updates == {"title": "new"}
    else:
        # A failed eager write leaves the field as the server has it.
        assert todo.title == "old"
        assert todo._pending_updates == {}


def test_query_with_unfollowed_redirect_raises(requests_mock: Any) -> None:
    """``allow_redirects=False`` with a redirect leaves no collection."""
    requests_mock.get(
        "https://example.com/v1/todos/",
        status_code=302,
        headers={"Location": "/v1/elsewhere/"},
    )

    with pytest.raises(RedirectError, match="status 302"):
        Todo.filter(request_options={"allow_redirects": False})


@pytest.mark.parametrize("status", [300, 304])
def test_filter_refuses_a_collection_redirect(
    requests_mock: Any, status: int
) -> None:
    """A collection answered with an unfollowed redirect has no items.

    Args:
        status: Redirect status that requests does not follow.
    """
    requests_mock.get(
        "https://example.com/v1/todos/", status_code=status, json=[{"id": 1}]
    )

    with pytest.raises(RedirectError, match=f"status {status}"):
        Todo.filter()
