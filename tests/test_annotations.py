"""Exercise annotations evaluated by Python."""

from typing import ClassVar

from eazyrest import JSONObject, json_object


def test_evaluated_class_var_annotation_is_not_a_field() -> None:
    """An evaluated ``ClassVar`` annotation declares a class attribute."""

    @json_object
    class Widget(JSONObject):
        """Model with an annotated class attribute."""

        class_url: ClassVar[str] = "/widgets/"

        id: int

    assert Widget._json_fields == {"id"}
    assert Widget(json={"id": 1}).url == "/widgets/1/"
