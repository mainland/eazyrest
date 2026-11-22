"""The object that ``create()`` gives ``merge_response()`` has no key."""

from __future__ import annotations

import pytest
import requests_mock

from eazyrest import API, JSONObject, ResponseShapeError, json_object

api = API("https://hook.example/")


def test_a_hook_reads_the_key_that_the_server_assigns_from_a_header() -> None:
    """A hook that keeps only what it sent still names a key it reads."""

    @json_object
    class Located(JSONObject):
        """A model whose server answers with a status and a Location."""

        class_url = "/located/"
        id: int
        name: str

        def merge_response(  # type: ignore[no-untyped-def]
            self, resp, current, sent, **kwargs
        ):
            """Take the key from the Location header."""
            key = resp.headers["Location"].rstrip("/").rsplit("/", 1)[-1]
            return {**current, **sent, "id": int(key)}

    class Unreading(Located):
        """The hook of the guide's example, which reads no key."""

        def merge_response(  # type: ignore[no-untyped-def]
            self, resp, current, sent, **kwargs
        ):
            """Return only what the request sent."""
            return {**current, **sent}

    Located.register_api(api)
    with requests_mock.Mocker() as mocker:
        mocker.post(
            "https://hook.example/located/",
            json={"status": "ok"},
            headers={"Location": "https://hook.example/located/7/"},
        )
        assert Located.create(name="a").pk == 7
        with pytest.raises(ResponseShapeError):
            json_object(Unreading).create(name="a")
