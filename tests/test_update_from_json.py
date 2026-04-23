"""Authoritative updates to complete and partial JSON objects."""

from typing import Any

from eazyrest import JSONObject, json_object

ROOT = "https://updates.example/"
URL = ROOT + "parents/1/"


@json_object
class Child(JSONObject):
    """A child with observable raw input."""

    class_url = "children/"
    id: int
    name: str
    raw: Any


@json_object
class Parent(JSONObject):
    """A model with an owner and an ordinary field."""

    class_url = "parents/"
    id: int
    name: str
    owner: Child
    raw: Any
