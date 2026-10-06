"""A relation between models of different APIs is refused at every use.

An object graph uses one API, so a relation field whose model and related model
are registered on different ``API`` objects has no API to load through. The
refusal is one check of the two classes, made whatever the field holds and
whether or not the object has loaded: a read and a full write. It raises
``UsageError`` before any request. A model that has no registered API agrees
with any. Nothing else about the APIs of a graph is checked.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlparse

import pytest
import requests_mock

from eazyrest import API, JSONObject, UsageError, json_object
from eazyrest._models import _api_registry

THING = {
    "id": 1,
    "name": "t",
    "owner": 5,
    "owners": [5],
    "org": 9,
    "ownerset": [],
    "names": [],
}
EMPTY = dict(THING, owner=None, owners=[])


@json_object
class Team(JSONObject):
    """A model at the end of a chain, with a plain bulk lookup."""

    class_url = "/teams/"
    id: int
    name: str


@json_object
class Org(JSONObject):
    """A model that is registered on no API, and relates to a team."""

    class_url = "/orgs/"
    id: int
    team: Team | None


@json_object
class Owner(JSONObject):
    """A model that belongs to an org."""

    class_url = "/owners/"
    id: int
    name: str
    org: Org | None


@json_object(write_only={"boss"})
class Thing(JSONObject):
    """The root of the graphs."""

    class_url = "/things/"
    id: int
    name: str
    owner: Owner | None
    org: Org | None
    owners: list[Owner]
    ownerset: set[Owner]
    boss: Owner | None
    names: list[str]


@json_object(read_only={"owner"})
class Audited(JSONObject):
    """A model whose relation to an owner only the server writes."""

    class_url = "/things/"
    id: int
    name: str
    owner: Owner | None


EMBEDDED_ORG = {"id": 9, "team": 3}


def owner_json(pk: int, org: Any = EMBEDDED_ORG) -> dict[str, Any]:
    """Return the JSON of the owner with key ``pk``, and its org as given."""
    return {"id": pk, "name": "o", "org": org}


def answer(request: Any, context: Any) -> Any:
    """Answer any request of any API as a server of the models would."""
    path = request.path.rstrip("/")
    if path.startswith("/owners"):
        if path == "/owners":
            return [owner_json(5)]
        return owner_json(int(path.rsplit("/", 1)[1]))
    if path.startswith("/orgs"):
        return EMBEDDED_ORG
    if path.startswith("/teams"):
        return {"id": int(path.rsplit("/", 1)[1]), "name": "tm"}
    if request.method == "POST":
        return dict(THING, id=2)
    if path == "/things":
        return [THING]
    return dict(THING, id=int(path.rsplit("/", 1)[1]))


@pytest.fixture
def mock() -> Iterator[requests_mock.Mocker]:
    """Answer every request, and record it."""
    with requests_mock.Mocker() as mocker:
        mocker.register_uri(requests_mock.ANY, requests_mock.ANY, json=answer)
        yield mocker


def register(
    monkeypatch: pytest.MonkeyPatch, **registered: API | None
) -> None:
    """Register the models that are named, and none for ``None``."""
    models = {
        "thing": Thing,
        "owner": Owner,
        "org": Org,
        "team": Team,
        "audited": Audited,
    }
    for name, model in models.items():
        monkeypatch.delitem(_api_registry, model, raising=False)
        api = registered.get(name)
        if api is not None:
            monkeypatch.setitem(_api_registry, model, api)


A = API("https://a.test/")
B = API("https://b.test/")
C = API("https://c.test/")


def read(obj: Any, field: str) -> Any:
    """Return a field of an object, as a field that has no declared type."""
    return getattr(obj, field)


def write(obj: Any, field: str, value: Any) -> None:
    """Assign a value that the field's declared type does not admit."""
    setattr(obj, field, value)


def loaded(json: dict[str, Any], api: API | None = None) -> Thing:
    """Return an object that has its JSON, and its own API if it is given."""
    return Thing(json=dict(json), api=api)


# Each use builds what it needs, which may send requests that no refusal
# precedes, and returns the call that must be refused.
Use = Callable[[], Callable[[], Any]]


def reading(json: dict[str, Any], field: str, api: API | None = None) -> Use:
    """Return a use that reads a field of an object that has its JSON."""
    return lambda: lambda: getattr(loaded(json, api), field)


def after_a_load() -> Callable[[], Any]:
    """Load an object whose relation is null, then read it."""
    thing = next(Thing.filter())
    return lambda: thing.owner


def after_a_refresh() -> Callable[[], Any]:
    """Read a null relation of a loaded object that then refreshes."""
    thing = loaded(EMPTY)

    def read() -> Any:
        thing.refresh()
        return thing.owner

    return read


def partial() -> Callable[[], Any]:
    """Read a relation that a partial payload lacks."""
    thing = Thing(id=1)
    thing.update_from_json({"id": 1, "name": "a"})
    return lambda: thing.owner


USES: dict[str, Use] = {
    "read of a key, loaded": reading(THING, "owner"),
    "read of a collection of keys, loaded": reading(THING, "owners"),
    "read of null": reading(EMPTY, "owner"),
    "read of an empty collection": reading(EMPTY, "owners"),
    "read of an embedded object": reading(
        dict(THING, owner=owner_json(5)), "owner"
    ),
    "read of a set of keys": reading(dict(THING, ownerset=[5]), "ownerset"),
    "read, not loaded": lambda: lambda: Thing(id=1).owner,
    "read, partial": partial,
    "read after a load": after_a_load,
    "read after a refresh": after_a_refresh,
    "save(full=True), not loaded": lambda: lambda: Thing(id=1).save(full=True),
    "save(full=True), loaded": lambda: lambda: loaded(THING).save(full=True),
    "save(full=True), null": lambda: lambda: loaded(EMPTY).save(full=True),
    "read, given an api=": reading(EMPTY, "owner", C),
    "read, not loaded, given an api=": lambda: (
        lambda: Thing(id=1, api=C).owner
    ),
}


@pytest.mark.parametrize("use", USES)
@pytest.mark.parametrize(
    "registrations",
    [
        {"thing": A, "owner": A},
        {"thing": None, "owner": None},
        {"thing": A, "owner": None},
        {"thing": None, "owner": A},
    ],
    ids=["one API", "none", "parent only", "related only"],
)
def test_a_relation_on_one_api_or_none_is_not_refused(
    mock: requests_mock.Mocker,
    monkeypatch: pytest.MonkeyPatch,
    use: str,
    registrations: dict[str, API | None],
) -> None:
    """A model with no registration agrees with any, and one API agrees.

    Args:
        use: The use of the relation.
        registrations: The APIs that the two classes are registered on.
    """
    register(monkeypatch, **registrations)
    # A use may be refused for another reason, such as a model with no API to
    # load through, but never for registrations that agree.
    refusal = ""
    try:
        USES[use]()()
    except UsageError as err:
        refusal = str(err)

    assert "different APIs" not in refusal


def test_a_full_save_leaves_a_read_only_relation_across_apis_unchecked(
    mock: requests_mock.Mocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A field that no write sends is no use of the relation."""
    register(monkeypatch, audited=A, owner=B)
    audited = Audited(json=dict(THING), api=None)

    audited.save(full=True)

    assert [r.method for r in mock.request_history] == ["PUT"]
    assert mock.request_history[0].hostname == "a.test"
    assert "owner" not in mock.request_history[0].json()


def test_a_relation_across_apis_is_refused_at_a_read_after_registering_later(
    mock: requests_mock.Mocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The classes are compared at each use, not when they are declared."""
    register(monkeypatch, thing=A, owner=A)
    thing = loaded(THING)
    assert read(thing, "owner").pk == 5

    monkeypatch.setitem(_api_registry, Owner, B)

    with pytest.raises(UsageError, match="different APIs"):
        _ = thing.owner


# How the org, which no API is registered for, is reached from the root.
ORGS: dict[str, Callable[[API | None], Any]] = {
    "built with an embedded org": lambda api: (
        read(
            Thing(json=dict(THING, owner=owner_json(5)), api=api), "owner"
        ).org
    ),
    "built with an org by key": lambda api: (
        read(
            Thing(json=dict(THING, owner=owner_json(5, 9)), api=api), "owner"
        ).org
    ),
    "queried": lambda api: read(next(Thing.filter(api=api)), "owner").org,
}


# An org that is read by its key has no API to load through unless the root was
# given one.
UNCHECKED = [
    (reached, given)
    for reached in ORGS
    for given in (False, True)
    if given or reached != "built with an org by key"
]


@pytest.mark.parametrize(("reached", "given"), UNCHECKED)
def test_a_model_with_no_api_between_two_registered_ones_is_not_checked(
    mock: requests_mock.Mocker,
    monkeypatch: pytest.MonkeyPatch,
    reached: str,
    given: bool,
) -> None:
    """Only the classes of a relation are checked, and each object loads alone.

    Thing and Owner are on A, Org on none, and Team on B. The outcome of
    reaching Team through Org is unspecified, but the object sends its request
    through its own client.

    Args:
        reached: How the org is reached from the root.
        given: Whether the root has ``api=``.
    """
    register(monkeypatch, thing=A, owner=A, team=B)
    org = ORGS[reached](A if given else None)
    team = org.team

    assert team.name == "tm"

    assert (
        mock.request_history[-1].hostname
        == urlparse(team.api.base_url).hostname
    )


@pytest.mark.parametrize("reached", ORGS)
@pytest.mark.parametrize(
    "registrations",
    [
        {"thing": A, "owner": A, "team": A},
        {"thing": None, "owner": None, "team": B},
        {"thing": None, "owner": None, "team": None},
    ],
    ids=["one API", "root on none", "none"],
)
def test_a_graph_with_agreeing_registrations_reads_through_a_model_with_none(
    mock: requests_mock.Mocker,
    monkeypatch: pytest.MonkeyPatch,
    reached: str,
    registrations: dict[str, API | None],
) -> None:
    """The same chain is read when its registrations agree.

    Args:
        reached: How the org is reached from the root.
        registrations: The APIs that the models are registered on.
    """
    register(monkeypatch, **registrations)

    assert ORGS[reached](A if registrations["thing"] else C).team is not None


def test_a_generator_that_reads_another_apis_relation_is_taken(
    mock: requests_mock.Mocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A value is read while it is consumed, as a list's is before the write.

    The generator reads a collection of relations of an object of another API,
    and the write only holds the names that it yields.
    """
    register(monkeypatch)

    def names() -> Iterator[Any]:
        old = Thing(json=dict(THING, owners=[owner_json(5)]), api=A)
        for owner in old.owners:
            yield owner.name

    kept = []
    for value in (list(names()), names()):
        new = Thing(json=dict(THING, owners=[]), api=B)
        write(new, "names", value)
        kept.append(new._pending_updates)
    created = Thing.create(api=B, names=names())

    assert kept == [{"names": ["o"]}, {"names": ["o"]}]
    assert created.pk == 2
    assert mock.request_history[-1].json() == {"names": ["o"]}


def test_a_generator_that_yields_another_apis_object_is_taken(
    mock: requests_mock.Mocker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A related object of another API that a one-shot value holds is taken."""
    register(monkeypatch)
    new = Thing(json=dict(THING, owners=[]), api=B)

    write(new, "owners", (Owner(id=n, api=A) for n in (1, 2)))

    assert new._pending_updates == {"owners": [1, 2]}
