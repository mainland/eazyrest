"""Run Python examples from the guide."""

import datetime
import re
from pathlib import Path
from typing import Any

from eazyrest import API, JSONObject, json_object

GUIDE = Path(__file__).resolve().parents[1] / "docs/guide.md"
_PYTHON_BLOCK_RE = re.compile(
    r"^```python\n(.*?)^```", re.MULTILINE | re.DOTALL
)


def run_guide_example(
    marker: str, *, doc: Path = GUIDE, **names: Any
) -> dict[str, Any]:
    """Run the one Python block in a document that contains ``marker``.

    Args:
        marker: Text that identifies the block, such as a class statement.
        doc: Markdown document that holds the block.
        **names: Names that the block uses but an earlier block defines.

    Returns:
        The global namespace of the block after it runs.
    """
    blocks = [
        block
        for block in _PYTHON_BLOCK_RE.findall(doc.read_text())
        if marker in block
    ]
    assert len(blocks) == 1, f"expected one block with {marker!r}"

    # Do not inherit this module's __future__ imports, so the block runs as it
    # would in a reader's module. The code is this repository's own guide.
    code = compile(blocks[0], str(doc), "exec", dont_inherit=True)
    namespace: dict[str, Any] = {"__name__": "guide_example", **names}
    exec(code, namespace)  # noqa: S102
    return namespace


def test_timestamp_example_encodes_datetimes_as_timestamps() -> None:
    """The ``TimestampObject`` conversion writes datetimes as timestamps."""
    base: Any = run_guide_example("class TimestampObject")["TimestampObject"]

    @json_object
    class Event(base):  # type: ignore[misc]
        class_url = "/events/"

        id: int
        when: datetime.datetime
        note: str

    when = datetime.datetime(2026, 1, 2, tzinfo=datetime.UTC)
    event = Event(json={"id": 1, "when": when.timestamp(), "note": "a"})

    assert event.when == when
    event.when = when
    assert event.json["when"] == when.timestamp()
    assert event.note == "a"


def test_enum_fallback_example_maps_unknown_values() -> None:
    """The ``_missing_()`` example maps values the enum lacks."""
    example = run_guide_example("def _missing_")
    status = example["TicketStatus"]

    assert status("open") is status.OPEN
    assert status("archived") is status.UNKNOWN


def test_merge_response_example_ignores_status_bodies(
    requests_mock: Any,
) -> None:
    """The ``merge_response()`` example keeps the sent fields."""
    example = run_guide_example("class StatusObject")
    base: type[JSONObject] = example["StatusObject"]

    @json_object
    class Ticket(base):  # type: ignore[valid-type,misc]
        class_url = "/tickets/"

        id: int
        title: str

    Ticket.register_api(API("https://api.example.com/"))
    requests_mock.patch(
        "https://api.example.com/tickets/1/", json={"status": "ok"}
    )
    ticket = Ticket(json={"id": 1, "title": "old"})

    ticket.title = "new"
    ticket.save()

    assert ticket.json == {"id": 1, "title": "new"}
