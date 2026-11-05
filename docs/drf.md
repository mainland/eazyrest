# Django REST Framework

This guide covers how to use `eazyrest` against a Django REST Framework API
when you care about lazy iteration, DRF's built-in pagination classes, and
explicit related-object prefetch.

## Keep collection iteration page-shaped

`eazyrest` can keep object creation lazy, but it does not invent pagination on
top of a single large API response. DRF's built-in pagination classes are
`PageNumberPagination`, `LimitOffsetPagination`, and `CursorPagination`. For
DRF apps, the best setup is:

- Paginate collection endpoints in DRF.
- Let `filter()` and `all()` read the pages. Each request fetches one page.
  `filter()` requests the first page when it is called, and each later page
  only when iteration reaches it.
- Call `get_page()` if you need to show one page at a time.

In practice, all three built-in DRF pagination classes can work with `eazyrest`
because they expose `next`, `previous`, and `results` in the response body.
`CursorPagination` is usually the best choice for large, append-heavy tables
because it gives stable traversal without large offsets.
`LimitOffsetPagination` is useful when clients need explicit window sizes and
offsets. `PageNumberPagination` is useful for smaller or more user-facing
collections where page numbers are part of the API contract.

## Read paginated DRF collections

Many DRF list endpoints return an envelope such as:

```json
{
  "next": "https://api.example.com/users/?cursor=abc",
  "previous": null,
  "results": [
    {"id": 1, "name": "Ada"}
  ]
}
```

If DRF pagination is not configured, list endpoints usually return a plain JSON
list. If pagination is configured, each response holds one page. `filter()` and
`all()` read both by default: their default `collection_items_from_response()`
hook reads each page with `collection_page()`, which handles unpaginated list
responses as well as paginated responses from `PageNumberPagination`,
`LimitOffsetPagination`, and `CursorPagination`. It requests the next page only
when iteration reaches it. With `prefetch=`, iteration reads ahead by up to
`prefetch_batch_size` objects, so a batch can span pages.

To show one page at a time, call `get_page()`, whose default
`collection_page()` hook reads the same page shapes. The page's `count`,
`next_url`, and `previous_url` come from DRF's `count`, `next`, and `previous`
members, and `next_page()` and `previous_page()` follow them.
`CursorPagination` reports no `count`.

With `PageNumberPagination`, a response usually looks like:

```json
{
  "count": 1234,
  "next": "https://api.example.com/users/?page=2",
  "previous": null,
  "results": [
    {"id": 1, "name": "Ada"}
  ]
}
```

With `LimitOffsetPagination`, a response usually looks like:

```json
{
  "count": 1234,
  "next": "https://api.example.com/users/?limit=100&offset=100",
  "previous": null,
  "results": [
    {"id": 1, "name": "Ada"}
  ]
}
```

With `CursorPagination`, a response usually looks like:

```json
{
  "next": "https://api.example.com/users/?cursor=cD0yMDI2LTA0LTAxKzEyJTNBMDAlM0EwMC4wMDAwMDAlMkIwMCUzQTAw",
  "previous": null,
  "results": [
    {"id": 1, "name": "Ada"}
  ]
}
```

The default `collection_page()` works the same way for all three pagination
styles because DRF exposes the next page as a URL in each case. The only
difference is how DRF encodes that URL.

## Pass through filtering, search, and ordering

DRF filtering backends are query-parameter based, so `eazyrest` can pass them
through with `filter()` keyword arguments. This works for django-filter fields,
`SearchFilter`, and `OrderingFilter`:

```python
active_users = User.filter(is_active=True)
matching_users = User.filter(search="ada")
ordered_users = User.filter(ordering="-created")
```

For query parameters that are not valid Python identifiers, pass a dictionary
with `**`:

```python
users = User.filter(**{"created-after": "2026-01-01T00:00:00Z"})
```

On the DRF side, keep sensitive filtering and ordering fields explicit. For
example, prefer explicit `filterset_fields`, `search_fields`, and
`ordering_fields` so clients cannot accidentally query or order by fields that
should not be exposed.

## Reject unknown filter parameters

django-filter passes every query parameter to a Django form whose fields are
the view's filters, and a form ignores data that it has no field for. A
parameter that names no filter, such as a misspelled field or a field missing
from `filterset_fields`, therefore filters nothing. `filter()` then returns
more objects than it should. `get()` and `get_or_create()` rely on the server
to apply every lookup parameter, so `get()` can return an object that does not
match, and `get_or_create()` can return one with `created=False` instead of
creating it. django-filter has no setting that rejects unknown parameters. Its
strict mode, which django-filter 2.0 removed, applied to invalid values, not
unknown names.

This filter backend answers a request that has an unknown parameter with a 400
response:

```python
from django import forms
from django_filters.rest_framework import DjangoFilterBackend
from django_filters.widgets import QueryArrayWidget, SuffixedMultiWidget
from rest_framework.exceptions import ValidationError
from rest_framework.settings import api_settings


class StrictDjangoFilterBackend(DjangoFilterBackend):
    """A DjangoFilterBackend that rejects query parameters nothing reads."""

    def filter_queryset(self, request, queryset, view):
        filterset = self.get_filterset(request, queryset, view)
        known = self.get_known_parameters(view, filterset)
        unknown = sorted(set(request.query_params) - known)
        if unknown:
            raise ValidationError(
                {name: ["Unknown query parameter."] for name in unknown}
            )

        return super().filter_queryset(request, queryset, view)

    def get_known_parameters(self, view, filterset):
        known = set(getattr(view, "extra_query_params", ()))
        if api_settings.URL_FORMAT_OVERRIDE:
            known.add(api_settings.URL_FORMAT_OVERRIDE)

        # The paginator and the other filter backends name their parameters
        # in attributes such as page_query_param, search_param, and
        # ordering_param.
        components = [getattr(view, "paginator", None), *view.filter_backends]
        for component in components:
            for attr in dir(component):
                value = getattr(component, attr, None)
                if attr.endswith("_param") and isinstance(value, str):
                    known.add(value)

        if filterset is not None:
            form = filterset.form
            for name, field in form.fields.items():
                key = form.add_prefix(name)
                widget = field.widget
                # Range and lookup filters read suffixed parameters, such as
                # price_min and price_max.
                if isinstance(widget, SuffixedMultiWidget):
                    known.update(
                        widget.suffixed(key, suffix)
                        for suffix in widget.suffixes
                    )
                elif isinstance(widget, forms.MultiWidget):
                    known.update(
                        key + suffix for suffix in widget.widgets_names
                    )
                elif isinstance(widget, QueryArrayWidget):
                    known.update((key, f"{key}[]"))
                else:
                    known.add(key)

        return known
```

It accepts the parameters that the view's filters read, including suffixed ones
such as `price_min` and `price_max` for a `RangeFilter` and `created_after` for
a `DateFromToRangeFilter`. It also accepts the parameters of the view's
paginator and other filter backends, such as `page`, `cursor`, `search`, and
`ordering`, and the `format` parameter. Use it in place of
`DjangoFilterBackend`, in a view's `filter_backends` or in the settings:

```python
REST_FRAMEWORK = {
    "DEFAULT_FILTER_BACKENDS": [
        "myapp.filters.StrictDjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
}
```

List a parameter that the view reads itself, such as `expand`, or that a custom
widget reads under another name, in the view's `extra_query_params` attribute.
The backend was tested with Django 5.2 and 6.1, DRF 3.15 and 3.18, and
django-filter 24.3 and 26.2, with page-number, limit-offset, and cursor
pagination.

## Choose a DRF pagination class

For large DRF APIs, `CursorPagination` is usually the cleanest built-in choice:

- Parent collections stay naturally page-oriented.
- Page traversal stays stable as rows are inserted.
- `eazyrest` can prefetch related objects for each batch of parent objects.

`LimitOffsetPagination` is a good fit when clients need explicit slices, such
as `?limit=100&offset=300`, and the result set is not so large that high
offsets become expensive. `PageNumberPagination` is a good fit when the API is
intentionally page-oriented, such as `?page=4`, and clients benefit from stable
page-number links.

With `PageNumberPagination` and `LimitOffsetPagination`, the iterator that
`filter()` returns has the collection's size as `count`, from the first page.
`CursorPagination` does not report a size, so `count` is `None`.

Follow `next` links in the collection hooks, as the default does by reading
each page with `collection_page()`, rather than in related-field conversion.
Related fields should describe one object's payload. Page traversal should
describe how to walk a collection endpoint.
