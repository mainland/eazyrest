"""Write responses apply returned fields over the submitted state."""

from typing import Any

import pytest
import requests

from eazyrest import API, JSONObject, WriteMode, json_object

ROOT = "https://writes.example/"
URL = ROOT + "rows/1/"


@json_object
class Row(JSONObject):
    """A resource with fields supplied by both caller and server."""

    class_url = "rows/"
    id: int
    name: str
    items: list[int]


@pytest.mark.parametrize("mode", ["lazy", "eager"])
@pytest.mark.parametrize("body", [None, {}, {"name": "server", "items": [3]}])
def test_write_merges_partial_response_body(
    requests_mock: Any, mode: WriteMode, body: dict[str, Any] | None
) -> None:
    """An absent body confirms the write and returned members override it."""
    row = Row(
        json={"id": 1, "name": "before", "items": [1]},
        api=API(ROOT),
        write_mode=mode,
    )
    previous = row.items
    patch = (
        requests_mock.patch(URL, status_code=204)
        if body is None
        else requests_mock.patch(URL, json=body)
    )
    row.name = "sent"
    row.save()
    assert patch.last_request.json() == {"name": "sent"}
    assert patch.call_count == 1
    assert row.pk == 1
    if body:
        assert row.name == "server"
        assert row.items == [3]
    else:
        assert row.name == "sent"
        assert row.items is previous


def test_failed_eager_write_keeps_previous_value(requests_mock: Any) -> None:
    """A refused request leaves the old cached field available."""
    row = Row(
        json={"id": 1, "name": "before"}, api=API(ROOT), write_mode="eager"
    )
    assert row.name == "before"
    requests_mock.patch(URL, status_code=400)
    with pytest.raises(requests.HTTPError):
        row.name = "after"
    assert row.name == "before"


def test_patch_of_a_partial_object_keeps_missing_fields_loadable(
    requests_mock: Any,
) -> None:
    """An empty confirmation cannot make a partial record complete."""
    row = Row(id=1, api=API(ROOT), write_mode="lazy")
    row.update_from_json({"name": "before"})
    requests_mock.patch(URL, status_code=204)
    row.name = "after"
    row.save()
    get = requests_mock.get(URL, json={"name": "after", "items": [2]})
    assert row.items == [2]
    assert get.call_count == 1
    assert row.pk == 1


def test_create_merges_sent_fields_and_loads_missing_ones(
    requests_mock: Any,
) -> None:
    """A key-only body retains submitted fields and excludes extra input."""
    Row.register_api(API(ROOT))
    post = requests_mock.post(ROOT + "rows/", status_code=201, json={"id": 1})
    get = requests_mock.get(
        URL, json={"id": 1, "items": [1], "name": "server"}
    )
    items = [1]
    row = Row.create(items=items, extra="submission")
    assert post.last_request.json() == {"items": [1], "extra": "submission"}
    items.append(2)
    assert row.json == {"id": 1, "items": [1]}
    assert row.items == [1]
    assert get.call_count == 0
    assert row.name == "server"
    assert get.call_count == 1


def test_create_with_full_body_is_not_partial(requests_mock: Any) -> None:
    """A complete echo supplies every field without a detail request."""
    Row.register_api(API(ROOT))
    requests_mock.post(
        ROOT + "rows/", json={"id": 1, "name": "remote", "items": []}
    )
    row = Row.create(name="local")
    assert row.name == "remote"
    assert row.items == []
    assert requests_mock.call_count == 1


def test_merge_response_can_be_overridden(requests_mock: Any) -> None:
    """A creation and an eager write can each ignore a status body."""

    class StatusRow(Row):
        def merge_response(
            self, resp: Any, current: Any, sent: Any, **kwargs: Any
        ) -> dict[str, Any]:
            assert resp.json() == {"status": "done"}
            return {"id": 1, **current, **sent}

    StatusRow.register_api(API(ROOT))
    requests_mock.post(ROOT + "rows/", json={"status": "done"})
    requests_mock.patch(URL, json={"status": "done"})
    row = StatusRow.create(name="created", extra="request only")
    assert row.json == {"id": 1, "name": "created"}
    row.set_write_mode("eager")
    row.name = "updated"
    assert row.json == {"id": 1, "name": "updated"}


def test_invalid_merge_result_keeps_the_fields_and_queued_write(
    requests_mock: Any,
) -> None:
    """An invalid result leaves the queued name available for retry."""

    class RetryRow(Row):
        def merge_response(
            self, resp: Any, current: Any, sent: Any, **kwargs: Any
        ) -> Any:
            current["items"].clear()
            if resp.content:
                return resp.json()
            return {**current, **sent}

    row = RetryRow(
        json={"id": 1, "name": "old", "items": [1]},
        api=API(ROOT),
        write_mode="lazy",
    )
    row.name = "new"
    patch = requests_mock.patch(URL, [{"json": []}, {"status_code": 204}])
    with pytest.raises(
        TypeError,
        match=r"RetryRow.merge_response\(\) must return a JSON object",
    ):
        row.save()
    assert row.json["items"] == [1]
    row.save()
    assert patch.call_count == 2
    assert patch.last_request.json() == {"name": "new"}
    assert row.items == []
