# Changelog

## 1.0.0 (unreleased)

eazyrest 1.0 is the first stable release. From 1.0 on, the names that the
`eazyrest` package exports and the behavior that the guide documents follow
semantic versioning. A breaking change waits for 2.0. A minor release may add
attributes to `JSONObject`, such as methods and hooks, so a model with a field
of a new attribute's name raises `ValueError` when it is decorated, until
`field_map=` gives the field another attribute name.

The tags `v1.0.0a1` through `v1.0.0a5` name commits from an earlier history
that was later rewritten. They are not ancestors of 1.0.0.

### Migrating from 0.9.0

Some entries refer to the `v1.0.0a5` development snapshot to explain changes
made on the way to 1.0.

#### Installation

- eazyrest no longer depends on `certifi`, `dateparser`, `pytimeparse2`,
  `typing_extensions`, or `tzlocal`. It depends on `requests` without its
  `socks` extra. Install `eazyrest[socks]` to send requests through a SOCKS
  proxy. Without it, the first request through one raises
  `requests.exceptions.InvalidSchema`.
- Every dependency now has a minimum version: requests 2.33.0, urllib3 2.8.0,
  isodate 0.7.2, and python-dateutil 2.9.0.post0.
- eazyrest requires Python 3.11 or later and supports Python 3.11 through 3.15.

#### Writes

- Assigning a field no longer sends a `PATCH` at once. By default, an object is
  in lazy write mode, and assignments wait for `save()`, which sends them in
  one `PATCH`. Call `save()` after changing an object, or construct the API
  with `API(url, default_write_mode="eager")`, or call
  `obj.set_write_mode("eager")`, to send each assignment as it is made.
- Assigning the key of an object that has its key raises `AttributeError` when
  the value names another key, where 0.9.0 sent a `PATCH` of the new key to the
  object's URL and, for an object that had not loaded, pointed the object at
  the new key. That covers the key field and `pk`. Assigning the key that the
  object has does nothing and sends nothing. An object of a keyed model must
  have its key at construction. To rename a resource on a server that allows
  it, send the write with the raw API, as `api.patch(obj.url, json={"id": 2})`,
  and build the object again from the response. A known key is also kept when
  the server names another one. A load, a write's response, and
  `update_from_json()` raise `ResponseShapeError`, a `ValueError`, and change
  nothing, where 0.9.0 replaced the object's JSON and so its key. A write's
  response that is refused leaves the pending updates. A key whose type is
  `int` or `str` refuses a value of another JSON type where it is given, as
  `User(id="1")` does for an `int` key, with `FieldConversionError`. So does a
  related object that a read builds from the server's JSON, and the error names
  the relation field.
- A write response is merged into the object through the new `merge_response()`
  hook, rather than replacing its JSON. A response without a body, such as
  `204 No Content`, keeps the values that were sent. `create()` keeps only the
  JSON-backed fields it sent, so a write-only key such as a password is not
  kept.
- A write follows no redirect. A 3xx response to a write, such as a 301 in
  answer to a `PATCH` to a URL without its trailing slash, raises
  `RedirectError`, and a lazy update stays pending. The message does not quote
  the `Location`, which is on the error's `response`. Send the write to the URL
  that the server expects, for example by setting `API.trailing_slash`.
- `create()` sends each field under its JSON key, as `field_map` names it, as a
  write does, where 0.9.0 sent the Python name.
- `create()` and `get_or_create()` on a model without a primary-key field raise
  `UsageError` before sending anything. 0.9.0 created such an object, and its
  `get_or_create()` returned one that matched if there was one. Look an object
  up with `get()` or `filter()`, which still work on such a model, and to add
  one, post to the endpoint with the API and build the object from the
  response's JSON with `json=`.
- `json` returns a new mapping on each call, with the object's pending updates
  laid over the server's JSON and no write-only field, where 0.9.0 returned the
  object's own mapping. Changing the mapping no longer changes the object. Code
  that changed it to change the object must assign fields. Its values are still
  the object's own, so a value in it must not be changed in place.
- `delete()` takes request options in `request_options=`, as `save()` and
  `create()` do, rather than as positional and keyword arguments for
  `API.delete()`. Replace `obj.delete(headers=h)` with
  `obj.delete(request_options={"headers": h})`.
- During `create()`, the object that `merge_response()` is called on is not the
  object that `create()` returns, and it has no key. Its `pk`, `url`, and
  `hash()` raise `UsageError`, and so does `==` with another object of its
  model. `v1.0.0a5` called the hook on the returned object, so a hook that kept
  something on `self`, such as an `ETag`, or read `self.pk`, no longer works
  for `create()`. Keep what is needed in the JSON that the hook returns, and
  read the key from the response.
- A model object inside the mapping that `json=` or `update_from_json()` is
  given raises `TypeError` with a message that says the object is no JSON
  value, where `v1.0.0a5` accepted it and kept a copy of the object in the
  JSON. The check covers container members, ordinary instance state, timezones,
  and bound receivers held by property accessors and weak references'
  callbacks. It runs before and after copying. Callable closures and weak
  targets are outside the check. Opaque native state follows Python's copy
  protocol.
- Constructor keywords are applied as assignments are, but none passes through
  a model's `__setattr__()`, which is no hook, the key included. `v1.0.0a5`
  passed each keyword through it. A class that defines `__setattr__()` sees an
  assignment and does not see a keyword.
- `create()` and `get_or_create()` refuse a response that cannot be the created
  object with a `ResponseShapeError` that holds the response, because the
  resource may exist. A body that is not one JSON object, an empty list or a
  list of several objects among them, raises it, where `v1.0.0a5` raised
  `DoesNotExist` or `MultipleObjectsReturned` for a list. So does a response
  that names another key than the request sent, where `v1.0.0a5` returned the
  object of the key that the response named, and a `save()` already raised for
  it. A response that names no key takes the key that the request sent.
- `create()` and `get_or_create()` resolve a name to its field before they
  apply its policy and conversion. `pk` and the key's JSON and write keys name
  the key, so `create(pk=7)` posts the key under its write key, where
  `v1.0.0a5` posted a member named `pk`. A read-only key is refused under any
  of its names, where `v1.0.0a5` posted it under its JSON key, and a key of
  another type, such as `"7"` for an `int` key, is refused before the `POST`
  under its write key too. The key is sent as it is built, so a `UUID` key
  given in compact uppercase is posted in its lowercase hyphenated form, as a
  full save puts it, where `v1.0.0a5` posted the spelling that it was given. A
  name that is the key's JSON or write key and also another field's raises
  `TypeError`. `get_or_create(pk=post)` for a `Post` object raises
  `FieldConversionError` naming the key field before the lookup, as
  `get_or_create(id=post)` does. The lookup of `get_or_create()` builds a key
  given under its JSON or write key as its creation does, so the query and the
  `POST` hold one spelling of a `UUID`, where the query sent the spelling that
  it was given. An upload in `files=` under any name of the key, or under a
  form key that a field of the request already writes, raises `TypeError`
  before the request, where `v1.0.0a5` sent it.
- In eager mode, assigning a field a value equal to one of its updates that has
  not been sent sends the `PATCH`, where `v1.0.0a5` sent nothing and left the
  update pending. An update is unsent when it was made in lazy mode, or when a
  change made in place was found as the object loaded missing fields.
- `create()` raises `TypeError` before any request for a value under a name
  that is no field when the value is a tuple or a mapping with a key that is
  not a string, which `get_or_create()` already refused, where `v1.0.0a5` sent
  the tuple as a list and the key as its text.
- A `write_options()` block that ends while a block of the same object that
  began later is still open raises `UsageError`, where `v1.0.0a5` left the
  first block's options on the object for every later write.
- A load, a write, or a creation that the server answers with a JSON scalar or
  `null`, for a class that does not override `object_json()`, raises
  `ResponseShapeError` that blames the response. It named a method that the
  program never wrote.
- The constructor checks every name and converts every value of its keywords
  before its first request, so a keyword that is refused after another, as a
  name that is no field, a read-only field, a second key, or a value that
  cannot convert, leaves no `GET` or `PATCH` behind. `v1.0.0a5` assigned the
  keywords in order, so the caller had no object after requests that had
  changed the server.
- An assignment to a public name that is no field raises `AttributeError` whose
  message says that the name is no field, where it said that the object has no
  such attribute, which is false of a property with a setter.
- `files=` of `create()` and `save()`, and `json=` of an object's constructor
  and of `update_from_json()`, raise `TypeError` naming the argument, before
  anything else, for a value that is no mapping of string names, as the other
  mapping arguments do. `v1.0.0a5` raised an `AttributeError` for `files=` that
  was a list of pairs, a string, or an integer, and from the library that sends
  it for a name that is no string, and the `ValueError` of `dict()` for a
  `json=` that was a list. A list of pairs is no longer taken as `json=`.
- `get_or_create()` refuses an argument that `create()` could not send before
  it sends the lookup. A model under a name that is no field, as in
  `get_or_create(x=User(id=1))`, raises `TypeError`, and a single item for a
  collection field raises `FieldConversionError`. The lookup's own checks come
  first, so a lookup parameter that requests would not send intact still raises
  `ValueError`. `v1.0.0a5` sent the lookup and raised only when nothing
  matched, so a call that a match satisfied is now refused. Pass such a value
  to `filter()` or `get()`.
- `create()` checks the key that it is given as the constructor does, before
  the `POST`. A key of another JSON type, such as `"1"` for an `int` key, or
  one that does not convert, such as `"not-a-uuid"` for a `UUID` key, raises
  `FieldConversionError` and sends nothing. It used to send the key and keep it
  as given.
- `create()` and the creation of `get_or_create()` refuse `None` for the key,
  under any of its names and in `fields=` or `defaults`, with
  `FieldConversionError` naming the key field and saying to leave the key out,
  before any request. `v1.0.0a5` posted `null`, and the creation then raised
  `ResponseShapeError` whatever the server answered, after the resource might
  exist.
- `save()` and `save(full=True)` raise `FieldConversionError` before any
  request, naming the field and, for a sequence, the item's position, when a
  bare key was added in place to a collection of related objects, as in
  `post.tags.append("b")`. `v1.0.0a5` sent the key and kept the bare value in
  the list. Add the related object, or assign the keys.
- A write or a load of one object that the server answers with an empty list or
  a list of several objects raises `ResponseShapeError` with the response, as
  `create()` does, and a write's updates stay pending. `v1.0.0a5` raised
  `DoesNotExist` or `MultipleObjectsReturned`, which describe a query.

#### Queries

- `filter()` and `all()` return iterators rather than lists, and the request is
  sent when they are called. Call `list()` on the result to iterate it more
  than once. The iterator is a `Results`, whose `count` is the collection's
  size when the response reports it.
- A collection request answered with a redirect that is not followed, such as a
  `304 Not Modified`, raises `RedirectError` rather than reading its body as
  the collection.
- `filter(url=...)` is removed, and raises `TypeError`. Override `class_url`,
  or call the API directly.
- Query parameters named after JSON-backed fields are encoded as `create()`
  encodes them: renamed by `field_map`, converted to JSON, and with booleans
  sent as `true` and `false`.
- A query parameter whose value requests would drop or change raises
  `ValueError` before the request: `None`, an empty collection or iterator, a
  mapping, or a collection holding `None` or another collection. In 0.9.0, such
  a constraint was silently omitted, so `get()` could return an object that
  does not match it.
- Each query method refuses the options of the query methods that it does not
  take, `api`, `prefetch`, `defaults`, `request_options`, `params`, and `url`,
  as keyword arguments. Pass a query parameter with one of these names in
  `params=`. `create()` reserves `api`, `fields`, `files`, and
  `request_options` and takes field values with those names in `fields=`.
- `get_or_create()` returns an existing object as the server sent it. 0.9.0
  assigned every keyword argument to the object it found, which sent a `PATCH`.
  To change the object, assign its fields and call `save()`.
- In `get_or_create()`, a key that contains `__` and is not a field, such as
  `name__iexact`, is sent only in the lookup, not in the creation payload.
  Every keyword argument is sent in the lookup's query string, so pass a value
  that only the creation needs, such as a password, in `defaults`.
- `DoesNotExist` and `MultipleObjectsReturned` derive from `EazyrestError`
  rather than directly from `Exception`, and their messages name the model and
  the lookup parameters, but not their values.
- A failed request raises `APIError`, or `NotFound` for a 404, instead of a
  plain `requests.HTTPError`. Both are `requests.HTTPError`, so existing
  handlers still catch them, but the message differs: it names the method, the
  URL's origin and path, with `?...` in place of a query, the status, and the
  members of a JSON body other than `detail`, and the parsed body is in `data`.
  `NotFound` is also a `DoesNotExist`, so a 404 on a lazy load is caught by
  `except DoesNotExist`. An override of `API.raise_for_response()` should raise
  subclasses of `APIError` and `NotFound` to keep both.
- A parameter that compares one value of a field, the field's name or a lookup
  with the suffix `exact`, `gt`, `gte`, `lt`, or `lte`, raises `ValueError`
  naming the parameter before any request when it is given a collection, as in
  `filter(id=[7, 8])`, `filter(owner=[7, 8])`, or `filter(due__gt=[a, b])`.
  `v1.0.0a5` sent such a collection repeated, which django-filter reads as its
  last value, so the query matched fewer objects than it named. Use a lookup
  that takes several values, as in `filter(id__in=[7, 8])`. The name of a field
  that is a collection still sends each item, and so does a value that the
  field's conversion takes whole. A path through a relation that compares one
  value does the same, as in `filter(owner__id=[7, 8])` or
  `filter(owner__id__gt=[1, 2])`, where `v1.0.0a5` sent the parameter repeated.
- The same holds when a field is named by its JSON key or its write key, as in
  `filter(postId=[7, 8])`, `filter(Title__gt=["a", "b"])`, or
  `filter(userId=[3, 4])`, and when a path through a relation starts with the
  relation's JSON key, as in `filter(userId__id=[3, 4])`, where `v1.0.0a5` sent
  the parameter repeated. So is it when the key holds `__`, as `doc__id` for a
  key `id` or `the__title` for a field `title`, which the query now reads as
  that key and not as another field's name and a suffix. A field that is a
  collection still takes a collection by its JSON key.
- A field's JSON key or write key sends no conversion, so it raises
  `ValueError` naming the parameter and advising the field's name, as in
  `filter(Span__in=Span(1, 2))` or `filter(Color=Color.RED)`, for a value that
  is no string, number, or `None`, such as a boolean, an enum member, a
  `datetime`, or an instance of a class that `conversions` registers, and for
  each such item of a lookup that takes several values. `v1.0.0a5` sent the
  value's `str()`, as `True` for a boolean, or its items. Pass it by the
  field's name, which converts it. The value's type must be exactly `str`,
  `int`, `float`, or `None`, so a member of an enum that mixes in one of them
  is refused too, also for a field that is declared as the enum. A model object
  given for a relation is still sent as its key, but one of another class
  raises `FieldConversionError` naming the field and both classes, as the
  field's name does, and one given for a field whose type is not defined yet is
  refused.
- A query that compares the model's own key under two names, as in
  `filter(pk=7, id=8)`, `filter(pk__exact=7, id=8)`, `filter(pk=7, postId=8)`,
  `filter(pk__gt=7, postId__gt=8)`, or `filter(pk=7, ident=8)` for a key with
  `write_map={"id": "ident"}`, raises `ValueError` naming both parameters
  before any request, and so do two parameters that are sent under one name, as
  in `filter(id=7, postId=8)`. `create(id=7, postId=8)` raises `TypeError`
  naming both. The key's JSON key, `postId` for a field `id`, is otherwise an
  ordinary query name, sent as given, and so is it with a suffix that compares
  no value, as `postId__icontains`.
- A lookup on a field, such as `status__in`, `due__gte`, or `flag__exact`,
  encodes each value as the field's own parameter does, where `v1.0.0a5` sent
  its `str()`: an enum member is sent as its value, a `datetime` as ISO 8601
  text, and `True` as `true`, and a value that the field refuses raises
  `FieldConversionError`. The suffixes that compare values of the field are
  `exact`, `in`, `range`, `gt`, `gte`, `lt`, and `lte`. A lookup is also sent
  under its field's JSON key, so `type___in` on a field `type_` with the key
  `type` is sent as `type__in`, where it was sent under the Python name. A
  field whose conversion writes every value as a list or an object, such as a
  `NamedTuple`, has no query string for its value, so a lookup on it, such as
  `point__exact=Point(1, 2)`, raises `ValueError` naming the parameter, and
  text such as `point__exact="1,2"` raises `FieldConversionError`, where
  `v1.0.0a5` sent the text as given. Filter such a field through a server
  filter under another name, as in `Todo.filter(point_text="1,2")`.
- A lookup whose name ends in `__in` or `__range` sends its values as one
  comma-separated parameter, `?id__in=1,2`, where `v1.0.0a5` sent the parameter
  repeated, `?id__in=1&id__in=2`. django-filter reads the joined form, and read
  only the last of the repeated one, so `id__in=[1, 2]` matched the object with
  key 2, and refused a repeated `__range`. The new attribute
  `API.list_lookup_style`, `"comma"` by default, and `"repeat"` for a server
  that reads repeated values with `getlist()`, chooses the form, and `Client`
  has it as a property. The value must be an iterable, so `"1,2"` and `7` raise
  `ValueError`, as does one value that the field's conversion takes whole, and
  as an empty iterable, a `__range` that does not have two items, an item whose
  text is empty, and an item whose text holds a comma do. A set is sent in
  sorted order. Join no values yourself: the guide advised that for
  django-filter's lookups, and it is no longer needed.
- A query on a set field sends the field's distinct keys, sorted, so
  `watchers={User(id=7), Admin(id=7)}` sends `watchers=7`, where `v1.0.0a5`
  sent a repeated key as many times as it was given. A set field that the
  server lists with a repeated key, as `["a", "a"]`, is the set `{"a"}`, so
  assigning the field its own value sends nothing.
- A set given to the parameter of a field that is a sequence, as
  `filter(tags={Tag(slug="b"), Tag(slug="a")})` for a `list[Tag]`, is sent
  sorted, where `v1.0.0a5` sent it in hash order, so the URL differed between
  processes. So is any other `collections.abc.Set` in a query, as a dict's key
  view, which is sorted now where `v1.0.0a5` sent it in its own order.
- `get_or_create()` raises `ValueError` naming the parameter, before any
  request, for a JSON key or write key that holds `__`, as `doc__id` for a key
  `id` or `the__title` for a field `title`, where `v1.0.0a5` looked up the name
  and then posted a body without the field. Look the key up as `id` or `pk`,
  and any other field by its name. A key whose field name holds `__` is looked
  up and created by that name.
- A query argument is read the same way whether or not its name is a field's.
  An iterable other than a string, bytes, or a mapping repeats the parameter,
  and its items are encoded by the field's conversion. A generator, `deque`,
  `range`, set, or dictionary view for the name of a collection field now
  repeats the parameter where it raised `FieldConversionError`, and a
  collection of models for a collection of related objects sends each primary
  key. An instance of a class that the field's conversion registers is one
  value, not its items, even if the class is iterable, and is refused if the
  conversion writes it as a list, where before it repeated the parameter with
  each item. A query argument must be finite, because the whole of it is read
  before the request is sent.

#### Hooks and pagination

- The hooks `collection_items()`, `collection_items_from_response()`,
  `collection_page()`, and `bulk_get_by_pks()` must accept `api=` and
  `**kwargs`, and `object_json()`, `merge_response()`, and
  `API.raise_for_response()` must accept `**kwargs`. A class that overrides one
  of them without, also an undecorated base class, raises `TypeError`, naming
  the hook, when it is defined. `api` is required in `bulk_get_by_pks()` too,
  so code that calls it itself must pass it. It returns a `Mapping` of the
  model's objects.
- Annotate a hook's response as `eazyrest.Response` and its client as
  `eazyrest.Client`. An override annotated `requests.Response` or `API` fails
  type checking.
- `filter()` reads a Django REST Framework page, a `results` list with a `next`
  link, by default, where `v1.0.0a5` raised `ResponseShapeError`. An override
  of `collection_items()` that only read such pages can go.
- A class that overrides only `collection_page()` now reads `filter()` and
  `all()` through it, as it reads `get_page()`. The default
  `collection_items_from_response()` reads the response with
  `collection_page()` and the pages that it links to, where `v1.0.0a5` read
  only Django REST Framework's page shape and a list, and a class for another
  page shape had to override `collection_items_from_response()` too. A class
  that overrides `collection_items()` or `collection_items_from_response()` is
  read through it as before. A page that a hook builds with `Page(...)` and no
  source ends `filter()` after its items.
- A request for a next page does not go through `API.get()`, and neither does
  one from `get_page(url=...)`, `next_page()`, or `previous_page()`, so an
  override of `get()` sees none of them. `v1.0.0a5` sent a next-page request
  through `get()`, so a subclass could count it, rewrite its URL, or add a
  credential there. Pagination now sends the request itself, with the session's
  headers, authentication, and hooks, the `request_options=` of a scoped query,
  and the API's limits, and checks the page's origin and each redirect as
  before. Move what such an override did to the session's configuration, its
  authentication handler, or a session hook. A subclass that sent a next-page
  request through the session directly now has the redirects of that request
  checked, and its session response hooks run.
- The default `collection_items_from_response()` returns a `Results` iterator,
  which reads once, for a list payload. Code that calls the hook itself and
  reads the result twice must make a list of it.
- The client that a query with `request_options=` passes to its hooks as `api`
  is a view of the API, not a copy of it. `v1.0.0a5` passed `copy.copy()` of
  the `API`, which shared its mutable attributes and copied its scalar ones, so
  a subclass that counted requests or refreshed a token in its own `get()` lost
  the requests of a scoped query. The view sends every request through the
  API's own `get()`, `post()`, `put()`, `patch()`, or `delete()` with the
  query's options, so the subclass sees them, though not a request for a page,
  which pagination sends directly. It is not an `API`, so
  `isinstance(api, API)` is false and a hook that checks it, or that casts
  `api` and assigns an attribute, changes: reading an attribute outside
  `Client`, such as `api.session` or a helper of your subclass, reads the
  API's, and assigning one raises `AttributeError`. A helper of your subclass
  that sends requests through its own `self` does not send the query's options.
  An object that a bulk hook builds with this `api` keeps the query's `api=`
  and none of its options, and registering the view with `register_api()`
  raises `TypeError`. A query without `request_options=` still passes its API
  itself.
- The view of the client that a query with `request_options=` passes to its
  hooks adds its options and nothing else. `v1.0.0a5` raised `RedirectError`
  from it for a 3xx that the request did not follow, so a hook that sent
  `allow_redirects=False` and read the response itself failed there, and not in
  a query without options. It gets the 3xx back now, as from the API. A query
  and a next-page request still raise `RedirectError` for an unfollowed 3xx.
- An item that `collection_items()`, `collection_items_from_response()`, or
  `collection_page()` gives, with a name that is no string, raises
  `ResponseShapeError` when the item is read, where `v1.0.0a5` built the object
  and kept the name in its JSON.
- A `bytearray` or `memoryview` from a collection hook raises `TypeError`
  naming the hook, and one assigned to a collection field raises
  `FieldConversionError`, as `bytes` does. In `v1.0.0a5` a `bytearray` assigned
  to a field was written as a list of integers, and one from a collection hook
  raised `ResponseShapeError` on its first item, which is an integer.
- A `count` below zero in a page is read as no count, as a `count` of another
  type is, so `Page.count` and the `count` of a query's results are `None`.
  `v1.0.0a5` passed the negative number on.
- `get_page(url=...)` raises `PaginationError` for every `url=` that it cannot
  parse, before anything is sent, and its message quotes none of the URL.
  `v1.0.0a5` raised `ValueError` for a bracketed host that is no address, as in
  `http://[bad/`, and for a bracket after a backslash, as in `//\[`, and
  requests' `InvalidURL` for a port out of range. `follow_next_links(url=...)`
  raises `PaginationError` for a URL that it cannot resolve, where it raised
  `ValueError`.

#### Primary keys and object state

- Two objects of one model with the same known primary key are equal, where
  0.9.0 compared them by identity, so a set or dict of them keeps one. The key
  is the one that the object has from construction, given or read from the JSON
  that built it. Two spellings of one `UUID` are one key, and two `str` keys
  that differ in case are two keys. A key of type `int` or `str` refuses a
  value of another JSON type where it is given, with `FieldConversionError`, so
  `User(id="1")`, `User(id=1.0)`, and `User(id=True)` raise, and so does a
  related object that a read builds from the server's JSON, with an error that
  names the relation field. Give the key in its field's type. A refresh leaves
  the key, the hash, and the `url` as they were. The alpha also accepted some
  keys that a load would then replace, changing the object's hash.
- A primary key is a `str`, an `int`, or a `UUID`, alone or inside `T | None`,
  `Annotated`, or a `NewType`. Any other key raises `TypeError` when the class
  is decorated, naming the field and the types that a key may be. 0.9.0
  accepted enums, datetimes, decimals, and relations as keys. `v1.0.0a5` also
  admitted an enum, a `Literal`, a `Decimal`, a `datetime`, a `date`, a `time`,
  a `timedelta`, a `bool`, a `float`, any class that a conversion converts, and
  a relation. A type that a conversion in the model's `conversions` converts is
  refused too, even a `NewType` of `str`, `int`, or `UUID`, and so is a `UUID`
  when the model replaces eazyrest's conversion of it. A conversion may map two
  of the service's identifiers to one value, as an enum's `_missing_()` does
  for a value that it does not list or a `datetime` does for timestamps that
  differ past the microsecond, and then a write to one resource changed
  another. Declare the key as the type that the service sends, and expose the
  richer value as a property, as in `id: str` with a property `code` that
  returns `Code(self.id)`. A key that was a relation, as `pk="user"` with
  `user: User`, is declared as the related model's key type, as `user_id: int`
  with `field_map={"user_id": "user"}`, and a property `user` that returns
  `User(id=self.user_id)` gives the related object. A key whose type names a
  class that is not defined yet raises the same `TypeError` when the key is
  first used. The guide's "What a key may be" shows both patterns.
- Every object of a model that declares a key field has its key from
  construction. `User()`, `User(id=None)`, and `User(name="a")` raise
  `TypeError` naming `User.id` and pointing to `create()`, and `json=` without
  the key, with `null` for it, or with a key that is not of the key's type, as
  `User(json={"id": "7"})`, raises `FieldConversionError` naming `User.id`.
  `v1.0.0a5` built such objects, with the key `None` or a `pk` that raised. A
  caller that built one to create a resource calls `create()` instead, and one
  that built a resource at a fixed URL, such as `/me/`, reads it with the API
  and builds the object from the response, as
  `User(json=api.json(api.get("/me/")))`, whose `url` is the model's own. A
  class that overrides `url` needs the key too. A query or a page whose item
  names no key that the model reads raises `ResponseShapeError` naming the key
  field and the item's position, and `create()` and `get_or_create()` raise
  `ResponseShapeError` after the `POST` when the response names none, saying
  that the resource may have been created, with the response as the error's
  `response`. An embedded related object without its key, as
  `"owner": {"name": "a"}`, raises `FieldConversionError` naming the relation
  field when the field is read. An object therefore always equals the objects
  of its model with its key and hashes, and the refusals of an object without a
  key in relation writes, queries, and prefetch are gone with it.
- A `UUID` key reads a string only in the hyphenated, compact, braced, or
  `urn:uuid:` form, in ASCII hex of either case, from the program, from JSON,
  in a query, and in a relation. Any other string raises `FieldConversionError`
  naming the field, where `v1.0.0a5` read every string that `uuid.UUID` reads,
  such as one with a `0x` prefix, a sign, surrounding whitespace, or digits
  that are not ASCII, as the UUID that its digits name.
- An object of a model whose key annotation names a class that is not defined
  yet, as during a circular import, raises the error that resolving the name
  raises when the object is built, a `NameError`, an `AttributeError` for a
  module's attribute, or a `TypeError` for a type alias's string that names
  nothing. `v1.0.0a5` built the object, whose `==` was `False` and whose `url`
  and `hash()` raised until the name was defined. A key that is refused once
  its name resolves raises its `TypeError` when an object is built, where `==`
  and `hash()` raised it. A relation to such a model, or to a model that is not
  defined yet, still lets its owner be built, and raises when it is read.
- `json_schema()` gives a primary key the type that its builder sends, in read
  and write schemas alike, without `null` for a key whose annotation is
  optional, and a single relation's read schema requires the related model's
  key in its embedded object form, as a collection of relations already did.
  `v1.0.0a5` allowed `null` for an optional key and any object for an embedded
  related object.
- The read schema from `json_schema()` requires the primary key's JSON name,
  where `v1.0.0a5` listed no required property, and the write schema requires
  nothing. A validator that checks a payload with the schema then refuses an
  object that lacks its key, as reading it does.
- A key is built from the value that the program or the server gives, before
  any conversion of the field, so no conversion can change which resource it
  names. `pk` and the key field read the key as it is built: an `int` or a
  `str`, or a `UUID` for a `UUID` key. A key given as a subclass, such as an
  `IntEnum` member for an `int` key or a `str` subclass for a `str` key, reads
  as the plain value, where `v1.0.0a5` returned the value as it was given. A
  `UUID` subclass whose `str()` prints other text names its UUID, where
  `v1.0.0a5` refused it with `FieldConversionError`.
- A key that a server sends in another JSON type than its field's, such as
  `"7"` for an `int` key, is refused as a key that the program gives is. An
  embedded related object whose key has another type raises
  `FieldConversionError` naming the relation field when it is read, and one in
  the JSON of an object or of a collection item is refused as a missing key is.
- `copy.copy()`, `copy.deepcopy()`, and `pickle.dumps()` of a model object
  raise `TypeError` naming the model. The error also occurs when deep-copying
  or pickling a container that holds a model, including when
  `dataclasses.asdict()` deep-copies a model field. A shallow copy of the
  container still shares the model. Loading a model pickle that `v0.9.0` or
  `v1.0.0a5` wrote raises `TypeError`, where it gave an object whose key, and
  for `v0.9.0` every field, raised `AttributeError` when read. Build another
  object with `Model(json=obj.json, api=api)`, which holds the pending changes
  of the first as loaded values. It does not hold a write-only value, a change
  made in place, or the loading of a partial object's missing fields. Build
  that object with `Model(pk=obj.pk, api=api)` and `update_from_json(obj.json)`
  instead. Or read the object from the server again. Pass the JSON or the key
  to a process pool or cache that pickles its arguments. Errors, `API` objects,
  and the views of a query still pickle.

#### Relations

- A field whose type is a model without a primary-key field now raises
  `TypeError` when the class is defined or, for a class defined later, when the
  field is first used. 0.9.0 read such a field but could not write it. Declare
  nested JSON without a key as a `TypedDict` or a dataclass. For a model class
  that is not decorated with `@json_object`, the error says to decorate it and
  that it also needs a key field, or to declare nested JSON as a `TypedDict` or
  a dataclass instead.
- A relation, assigned, given to `create()` or a query, or in a collection of
  relations, refuses an object of a class that is neither the field's model nor
  a subclass of it with `FieldConversionError`. 0.9.0 sent that object's key on
  assignment, raised `TypeError` from `create()`, and sent the object's
  `repr()` as the parameter of a query. A model object given for a primary key
  is refused too.
- `Hyperlinked()` and the hook `bulk_get_by_urls()` no longer exist, so
  importing `Hyperlinked` raises `ImportError`. Declare the relation by key, as
  `owner: User`, which the server's serializer sends as the related object's
  primary key, or as an embedded object. A relation by key is read, written,
  queried, and prefetched with `bulk_get_by_pks()`. An object that is known
  only by its URL no longer exists.
- A field that is a collection of related objects must say whether the order of
  its items counts. `Collection[User]` and `Iterable[User]`, also optional or
  in a `NewType`, raise `TypeError` when the class is decorated, naming the
  field, where `v1.0.0a5` read the first as a tuple and the second as a lazy
  collection that could be iterated once. Declare a sequence, such as
  `list[User]` or `Sequence[User]`, or a set, such as `set[User]`. A change
  made in place is found by comparing the items' keys, in order for a sequence
  and without order for a set, so replacing an item with an object of the same
  key is not a change. A set is sent as its distinct keys, sorted.
- Store each collection of relations in an exact `list`, `tuple`, or
  `collections.deque`. A set field also accepts an exact `set` or `frozenset`.
  JSON arrays already meet this rule. Materialize each relation inside caller
  JSON and collection hook records before handing off the record. For a
  sequence field, put the items in their intended order. Assignments can still
  take iterables.
- The items of a collection of related objects are not optional and are not
  collections of related objects. `list[User | None]`, `set[User | None]`, and
  `tuple[User | None, ...]` raise `TypeError` when the class is decorated,
  naming the field, as do `list[list[User]]`, `list[set[User]]`, and any other
  collection of such collections. `v1.0.0a5` admitted both, and read a `null`
  item as `None`, though the server's serializer never sends one. Declare the
  items as `User`, and the collection optional if the server may send none.
- An item of a collection of relations has a key. An item that the server
  embeds without one, such as `{"name": "x"}` for a `list[User]`, raises
  `FieldConversionError` naming the field and the item's position when the
  field is read, where `v1.0.0a5` read it as an object whose `pk` was `None`.
  Declare items that have no key as a `TypedDict` or a dataclass. The read JSON
  schema of such an item requires the related model's key.
- A `null` item in a collection of relations raises `FieldConversionError`
  naming the field and, for a sequence, the item's position, when the field is
  read, and before any request when a `None` item is assigned, added in place
  and saved, or given to `create()`. `v1.0.0a5` read it as `None`, kept it in a
  set, and sent it as `null`.
- `update_from_json()` keeps the related objects of a relation field whose JSON
  the payload leaves unchanged, as a load does, so that a related object keeps
  its unsaved changes when a payload repeats the field's JSON, where `v1.0.0a5`
  read new related objects and dropped the changes. A payload that names
  another key, or that embeds the same key with another member changed, or
  gives the bare key where an object was embedded, still gives new objects, and
  a change made in place to the field's own collection and a pending update of
  the field are still discarded.
- A set, a frozenset, or another set-like value given to a sequence field,
  whatever its items, as `post.tags = {tag_a, tag_b}` for `tags: list[Tag]` or
  `post.labels = {"a", "b"}` for `labels: list[str]`, also for a `tuple`, a
  `deque`, or an inner list of a nested list, or to `create()` or
  `get_or_create()`, raises `FieldConversionError` naming the field and saying
  that a set has no order to write, before any request. A set put into a nested
  sequence in place is refused when `save()` would send it. `v1.0.0a5` wrote
  the items in the set's iteration order, which differs from one run to the
  next for a model's hash and for a string's, so equal sets could send
  different bodies and a save could send a change for an equal set. A set field
  still takes a set, and a query still sends a set sorted, but
  `get_or_create()` with such a set raises before its lookup, since its
  creation could not write it. `encode_json()` refuses such a set for a
  sequence annotation with a `TypeError`, where `v1.0.0a5` returned its items
  in iteration order. Give `sorted()` or `list()` of the set, or annotate the
  field as a set.
- A related object's key that the JSON holds in a form that the key's type
  cannot build, such as `7.0` for an `int` key, equals no key that a program
  writes, so assigning the key or an object of that key over it sends the
  write, for a relation, a sequence of relations, and a set of them. It
  compared equal to `7`, and nothing was sent, so the field kept raising.
- A relation refuses an object of a subclass that chose another primary key
  with `pk=`, with `FieldConversionError` naming the field, in an assignment,
  `create()`, and a query. Prefetch raises `TypeError` for such an object that
  `bulk_get_by_pks()` returns. They used to write the subclass's key, which
  names another resource of the related model. Give the relation an object of
  the related model's own key.
- A relation builds the key of a related object that the program gives it with
  the related model's key constructor, as it builds one that it reads. An
  assignment, `save()`, `create()`, a query, and a lookup such as `owner__in`
  refuse an object whose key that model would not read, with
  `FieldConversionError` naming the relation field, where `v1.0.0a5` wrote the
  key's JSON as it was, which could be `true`, a list, or a mapping that a
  server may read as an embedded object. A `save(full=True)` that reads an
  embedded key of another JSON type from the object's own JSON raises the same
  error before the `PUT`, where it sent the key. A key that the program gives
  to a relation as it is, as in `post.owner = 7`, `create(owner=7)`, or
  `filter(owner=7)`, is built by the same constructor. Where `v1.0.0a5` sent
  `"7"`, `true`, or a list for an `int` key, and read a mapping back as an
  embedded object, they now raise `FieldConversionError` naming the relation
  field before any request, and in the `__in` and `__exact` lookups of a
  relation, which sent a bare value as it was given. A query that compares the
  model's own key, such as `User.get_or_create(id="7")`,
  `User.filter(pk__in=["7"])`, or `User.filter(id__range=["1", "9"])`, raises
  before its request, where it sent the request first or sent the text as
  given.
- A model object given alone as the value of a collection of related objects,
  as in `Team.create(members=user)` or `team.members = user`, raises
  `FieldConversionError` even if the model defines `__iter__`. It was written
  as the members that its iteration yields, each as a key, so a model that
  iterates as `1, 2, 3` sent `{"members": [1, 2, 3]}` and related the wrong
  objects. `get_or_create()` refuses it before the lookup. Pass `[user]`.
  `filter()` and `get()` still take one model for a collection field and send
  its key.
- Assigning a relation, or a collection of relations, the object or the
  collection that it holds sends nothing when the server embedded the object,
  as `post.owner = post.owner` for `"owner": {"id": 7, "name": "a"}`, where
  `v1.0.0a5` sent `{"owner": 7}`. An assignment compares the keys. Another key
  is still sent.
- A query with `prefetch=` raises `TypeError` before any request if the model's
  `prefetch_batch_size` is not an `int`, and `ValueError` if it is below 1,
  where `v1.0.0a5` read no object for 0, and raised the `ValueError` of
  `itertools.islice()` after the request for another value. `None` reads the
  collection as one batch.
- A query keeps the `prefetch_batch_size` it checked before its request, for
  its batches and for the pages that it continues to. Changing the setting
  while a query runs does not change that query, where a size changed to 0
  after the request read no parents.
- A prefetched relation matches the objects that `bulk_get_by_pks()` returns by
  the key that each object holds, compared as `==` compares keys, not by the
  key of the returned dictionary, so `str` keys `"a"` and `"A"` get two
  objects.
- Prefetch raises `TypeError` when `bulk_get_by_pks()` returns an object that
  is not an instance of the related model or of a subclass of it, naming the
  hook, the model, the field, and the class returned. A parent whose key
  matched such an object used to read it, an object of another model and
  resource.
- Prefetch builds each key that the parent payloads hold with the related
  model's key constructor before it calls `bulk_get_by_pks()`, each distinct
  value once. A value that model cannot build as a key, such as `"7"` or `true`
  for an `int` key, or a list, raises `FieldConversionError` naming the
  relation field before the method and its request. `v1.0.0a5` passed `"7"` and
  `true` on, where `true` and `1` were one key, and raised `ResponseShapeError`
  for a list. The method receives the keys as the related model writes them.
- A field named twice in `prefetch=`, as in `prefetch=["owner", "owner"]`,
  raises `ValueError` naming the field before any request, where `v1.0.0a5`
  called `bulk_get_by_pks()` once for each copy with the same keys. Name each
  field once.
- `prefetch=` takes a field name or a sequence of field names, and anything
  else raises `TypeError` naming `prefetch=` before any request. A mapping used
  to prefetch its keys, bytes were read as integers, and an `int` raised the
  bare `TypeError` of `tuple()`. Pass a list or a tuple, not a set or a
  generator.
- A query reads the `prefetch=` sequence once, so that the fields it checks are
  the fields it prefetches, and the check for a field named twice sees the same
  names. A list that changed as it was read used to be checked as one list and
  prefetched as another.
- Every object of a graph must use the graph's API: the `api=` that the query
  was given, or else the API registered for the class that it reads. The
  library checks the classes of a relation, and not the API that each object
  was given. A relation between two models that are registered on different
  `API` objects raises `UsageError` at every use, before any request, whatever
  the field holds, a bare key, `null`, or an empty collection included, where
  `v1.0.0a5` loaded the related object through the API registered for its own
  class. A read, an assignment, a constructor keyword, `create()`,
  `get_or_create()`, a prefetch, and `save(full=True)` raise alike. A graph
  that mixes APIs in any other way, through `api=`, a model with no registered
  API between two registered ones, a subclass registered on another API, or an
  object of another API that is assigned, appended in place, or returned by a
  bulk hook, is unsupported and its outcome is unspecified, except that each
  request goes through the client of the object or query that sends it. A model
  with no registered API still takes the `api=` of its parent. Read the key of
  a relation to a model of another API and call that model's `get()`.
- The objects that a bulk hook returns, and the objects that they reach, keep
  the query's `api=` and none of its request options when they use the client
  that the query passed to the hook, where `v1.0.0a5` kept the options on every
  object that the hook built. An object that uses another client is left as it
  is.

#### Fields and conversion

- Fields convert their values by annotation. `datetime`, `date`, `time`,
  `timedelta`, `UUID`, `Decimal`, enum, optional, collection, and
  related-object fields read and write their JSON forms, and so do their items,
  as in `list[datetime.datetime]`. A set writes its items in a fixed order, so
  equal sets write equal JSON.
- A `datetime` field writes ISO 8601 rather than a timestamp, and reads ISO
  8601 or a Unix timestamp. `parse_datetime()` no longer uses `dateparser` or
  the local time zone, so it reads only what a field reads, and its
  `use_dateparser` and `tzinfo` arguments are removed. To write timestamps,
  replace the `datetime` conversion in a model's `conversions`, as the guide
  shows. A `datetime` whose UTC offset is not a whole number of minutes raises
  `FieldConversionError` rather than writing an offset that ISO 8601 lacks.
- A `timedelta` field writes an ISO 8601 duration. `parse_duration()` rejects
  years and months, whose length varies, no longer reads the `:SS` and
  `D:HH:MM:SS` forms, such as `":30"` and `"1:02:03:04"`, although it still
  reads `"1:30"` and `"1 02:03:04"`, and reads microseconds. A value out of
  range raises `ValueError` rather than `OverflowError`.
- A value that a field cannot convert raises `FieldConversionError`, which is
  both a `TypeError` and a `ValueError`. Its message names the model and field
  but not the value.
- Assigning a non-collection to a collection field, or a `datetime` to a `date`
  field, raises.
- A field typed as a subclass of a type that converts, such as a subclass of
  `datetime`, converts as that type, and a `NewType` as its supertype, where
  0.9.0 read their JSON values unchanged.
- A `TypedDict` field converts its declared keys by their annotations, and a
  `dict[str, T]` or `Mapping[str, T]` field its values, where 0.9.0 returned
  the JSON value unchanged. Undeclared keys are kept.
- Fixed-length tuples and `NamedTuple`s convert as JSON arrays by position, and
  standard library dataclasses as JSON objects by field, where 0.9.0 returned
  the JSON value unchanged. `tuple[T]` is a tuple of one item, as Python's
  types say, so annotate a tuple of any length as `tuple[T, ...]`. A union
  converts only if each of its members passes through unchanged, as
  `int | str`'s do.
- A mapping whose keys are not strings, a model inside a mapping or a
  fixed-length tuple, and any parameterized type whose items eazyrest does not
  convert, such as `Counter[str]`, raise `TypeError` when the class is defined,
  naming the field, because eazyrest cannot read them as their types. So does a
  union with a member that converts, such as `str | datetime`. Inside a
  `TypedDict`, `NamedTuple`, or dataclass, any of these, and a model, raise
  `FieldConversionError` when the field is first used. Annotate their JSON
  form, such as `dict[str, Any]`. eazyrest does not convert a model inside one
  of these either, so annotate it with its primary key type, such as `int`.
  `MutableSequence`, `Collection`, `Set`, `MutableSet`, `deque`, and
  `MutableMapping` fields convert their items, where 0.9.0 returned them
  unchanged.
- Assigning a value that is not JSON to a field, such as an `IPv4Address`
  without a conversion, or a float that is not finite, raises
  `FieldConversionError` naming the field, rather than failing when the request
  is sent.
- A `Literal` field reads the JSON value of one of its enum members as the
  member, and writes the member as that value, where 0.9.0 read the JSON value
  unchanged.
- `from_json()` and `to_json()` are no longer override points. Declare a
  model's `conversions` instead, mapping each type to a `Conversion` that
  decodes and encodes it, as the guide's Custom field conversion section shows.
  `create_related()` is private. A class that still overrides either method
  with 0.9.0's `ty` parameter, as `from_json(self, value, ty)`, raises
  `TypeError` when it is defined, since the override would never be called.
- A field type that eazyrest has no way to convert is refused, where `v1.0.0a5`
  read and wrote its JSON as it was. That covers `bytes` without a conversion,
  `Hashable`, `type`, `Callable`, a bare `set`, `frozenset`, `Mapping`, or
  `Sequence`, their aliases in `typing`, and any class that no entry of
  `conversions` converts, a subclass of `str` or `int` among them, at the field
  and inside a collection, a mapping, a union, or a `TypedDict`, `NamedTuple`,
  or dataclass. A `NewType` of `str` or `int` serves for a key. Annotate the
  field `Any` to keep its JSON, give a bare collection its items, as `set[Any]`
  or `Mapping[str, Any]`, or register a `Conversion` for the class. A
  subclass's `conversions` decide for the fields that it inherits.
- A `Literal` or an enum with a value that is not a JSON scalar, such as
  `Literal[b"x"]` or an enum whose members are tuples, or a float that is not
  finite, as `Literal[math.inf]`, raises `TypeError` when the class is
  decorated. `v1.0.0a5` accepted it, though no JSON value read as such a member
  and its schema held a value that JSON cannot write. An enum with an entry of
  its own in `conversions` is not checked.
- An enum with a member whose value is `None`, or a `Literal` that holds such a
  member, raises `TypeError` naming the field and the member when the class is
  decorated, since every field reads `null` as `None`, so the member could
  never be read. `v1.0.0a5` accepted both.
- A set or frozenset whose items have no hash, as `set[dict[str, int]]`,
  `frozenset[list[int]]`, or a set of a dataclass that is not frozen, raises
  `TypeError` naming the field and the item type when the class is decorated.
  `v1.0.0a5` accepted it, read an empty array as an empty set, and refused any
  other value when the field was read. Use a list, a tuple, or a frozen
  dataclass.
- `JSONObject.from_json()` and `to_json()` are gone, and so are the exports
  `AnalyzedType`, `BaseType`, `CollectionType`, `OptionalType`, `PydanticType`,
  and `RelatedType`. Declare conversions instead, as
  `conversions = {T: Conversion(decode=..., encode=..., schema=...)}` on a
  model's base class, and encode a request body with
  `encode_json(value, annotation, model=...)`. A class that still overrides
  either method with its `conversion` parameter raises `TypeError` when it is
  defined, since the override would never be called. No public function decodes
  a value as a field does, so code that called `from_json()` to read an
  action's response must construct a model or read the JSON itself.
- eazyrest has no Pydantic integration. The `pydantic` extra and the
  `eazyrest.pydantic` module, with its types `Datetime`, `Date`, `Time`,
  `Duration`, `UUID`, and `Decimal`, are gone, and a field converts by its
  declaration and its model's conversions alone, whether or not Pydantic is
  installed. A field whose type is a Pydantic model, a class derived from
  `BaseModel` or `RootModel`, or whose class has a Pydantic config, as
  `pydantic.with_config()` gives one, raises `TypeError` when the class is
  decorated, naming the class, unless an entry of the model's conversions
  converts that class. The same holds for such a class inside the type. A class
  with Pydantic's schema hook is refused the same way. `Annotated` metadata for
  Pydantic, such as `Field(gt=0)`, `Field(alias=...)`, `AfterValidator`, or the
  encoders in `Base64Bytes`, raises `TypeError` when the class is decorated, at
  the root of a field and at every member that eazyrest walks, and a conversion
  for the underlying type does not exempt it. Remove the metadata, or register
  a conversion for the type. The constraints of `annotated_types` are not
  refused. A native `TypedDict` keeps the keys that it does not declare, where
  a Pydantic model dropped them, and a dataclass refuses them. Validation
  belongs to the application: check a value before it is assigned, or in the
  `decode` and `encode` of a conversion, which report a bad value by raising
  `TypeError` or `ValueError`. To give a type its wire format, register a
  `Conversion` for it, as for bytes that the server sends as base64:

  ```python
  import base64

  from eazyrest import Conversion, JSONObject, json_object


  class APIObject(JSONObject):
      conversions = {
          bytes: Conversion(
              decode=lambda value, cls: base64.b64decode(value),
              encode=lambda value, cls: base64.b64encode(value).decode("ascii"),
              schema={"type": "string", "format": "base64"},
          ),
      }


  @json_object
  class Logo(APIObject):
      class_url = "/logos/"

      id: int
      image: bytes
  ```

- A plain `TypedDict`, `dict[str, T]`, fixed-length tuple, `NamedTuple`, or
  dataclass field converts its keys, items, or fields, where `v1.0.0a5` kept
  their JSON, so a `datetime.datetime` under a `TypedDict` key reads as a
  `datetime`. Annotate the JSON form, such as `dict[str, Any]`, to keep the
  JSON, or `Any` to keep any JSON, since `dict[str, Any]` now requires a JSON
  object. Types whose JSON would read as another type, such as a mapping whose
  keys are not strings, a model inside a mapping, or a union with a member that
  is not a JSON scalar, such as `list[str] | str` or
  `dict[str, Any] | list[Any]`, raise `TypeError` when the class is defined,
  naming the field, or `FieldConversionError` when the field is first used if
  they are members of a `TypedDict`, dataclass, or `NamedTuple`. Annotate such
  a union `Any`. A dataclass field reads an instance, where `v1.0.0a5` read a
  `dict`, and refuses a key that the dataclass lacks and a `dict` assigned to
  it. A `NamedTuple` with defaults refuses a shorter array. A parameterized
  generic `TypedDict`, and a parameterized type whose items eazyrest does not
  convert, such as `Counter[str]`, raise `TypeError` when the class is defined.
- A field annotated with a tuple class whose fields have no annotations, as
  `collections.namedtuple()` makes one, raises `TypeError` when the class is
  defined, unless a conversion converts the tuple class. Declare it with
  `typing.NamedTuple`.
- A plain `TypedDict`, dataclass, or `NamedTuple` whose field's annotation
  names a type that is imported only under `TYPE_CHECKING` raises
  `FieldConversionError` when the field is first used, where `v1.0.0a5` passed
  its JSON through. Import the type at run time.
- A field whose type is a `TypedDict` that is closed or has extra items (PEP
  728), or a subclass of one, which PEP 728 closes too, raises
  `FieldConversionError` naming the field when the field is first used, also
  inside an optional or a collection, where `v1.0.0a5` kept its JSON. Annotate
  the JSON form, such as `dict[str, Any]`.
- `tuple[T]` is a tuple of exactly one item, so a longer array raises
  `FieldConversionError`, where `v1.0.0a5` read an array of any length as a
  tuple. Annotate a tuple of any length as `tuple[T, ...]`. A bare `tuple`
  field reads a tuple, where `v1.0.0a5` read a list.
- `MutableSequence`, `Collection`, `Set`, `MutableSet`, `deque`, and
  `MutableMapping` fields convert their items, where `v1.0.0a5` returned the
  JSON values, and the abstract types read as concrete ones: `Collection` as a
  tuple, `Set` as a `frozenset`, and `MutableSet` as a `set`, where `v1.0.0a5`
  read a list.
- A field typed as a subclass of a type that converts, such as a subclass of
  `datetime`, converts as that type, and a `NewType` as its supertype, also
  when the supertype is a named alias or an `Annotated`, where `v1.0.0a5` read
  their JSON values unchanged.
- A `Literal` field reads the JSON value of one of its enum members as the
  member, where `v1.0.0a5` read the JSON value. It reads any value that the
  enum maps to one of the `Literal`'s members, as an enum field does, so a
  member that the enum's `_missing_()` finds for `"OPEN"` is read as the
  member. It looks for the JSON value of any enum member first, then for a
  plain member, and then asks each enum in the order of the resolved `Literal`
  annotation, so a plain member such as `"archived"` is read as itself, as
  `v1.0.0a5` did, and not as the member that an enum's `_missing_()` maps it
  to. Python can reuse one annotation for two optional fields that list the
  same members in opposite orders, and both fields then use that annotation's
  order. A field that needs a particular fallback should use one enum with a
  `_missing_()` that implements it.
- A `Literal` of the members of an `IntFlag`, or of a `Flag` with
  `boundary=KEEP` and `Flag`'s own `_missing_()`, reads any integer that is not
  a member's value, a negative one included, as the integer, as `v1.0.0a5` did.
  It does not ask the enum about such an integer, since the enum would keep a
  member for each one that a response sends. A field declared as such a flag
  keeps one member per distinct value, as it did in `v1.0.0a5`, and the guide
  says so.
- `decimal.Decimal` and `datetime.time` fields read as `Decimal` and `time`,
  where `v1.0.0a5` left the strings. A decimal string with spaces, such as
  `" 1.0 "`, is refused, and `Decimal("1E+2")` writes `"100"`. `deque[T]` reads
  a `deque`.
- `parse_duration()`, and so a `timedelta` field, refuses a string with
  whitespace before or after it, such as `" 1h "`, with `ValueError`, as a
  date, a time, and a decimal do. `v1.0.0a5` stripped it. Whitespace between
  the parts of a duration, as in `"1h 30m"`, is still allowed.
- A value that cannot be written as JSON, such as a float that is not finite,
  raises `FieldConversionError` when it is assigned, where `v1.0.0a5` accepted
  the assignment. Inside a type that eazyrest does not convert, such as an
  `Any` field or a value of `dict[str, Any]`, a tuple, which reads back as a
  list, and a mapping whose keys are not strings are such values. Assign a list
  instead of a tuple. An extra of `create()` that is a float that is not
  finite, or an integer of more than 4300 digits, raises `ValueError` naming
  the value as `[key]`, or as `[key][2]` for the third item of a list, before
  any request, also when `files=` sends it as a form field.
- A field of a plain type writes the plain value of a subclass of `str`, `int`,
  or `float`, such as a member of an enum that mixes in one of them, in a JSON
  body, in a form field of a write with `files=`, in a query by the field's
  name, and from `encode_json()`, also inside `Any`, `list`, and `dict` values,
  a `TypedDict`, and a dataclass. `v1.0.0a5` sent Python's `str()` of such a
  value in a form field and in a query, as `Level.HIGH` for `3`, so a lookup
  and the creation by `get_or_create()` named different values.
- An integer of more than 4300 digits, which Python cannot write as text,
  raises `FieldConversionError` when it is assigned or given to `create()` or
  `get_or_create()`, and `ValueError` from `encode_json()` and from a query. An
  enum or a `Literal` with such a value raises `TypeError` when the class is
  decorated. `v1.0.0a5` queued the assignment, so that every later `save()`
  raised `requests.exceptions.InvalidJSONError`.
- A value that nests more than 127 levels deep, or that holds itself, raises
  `FieldConversionError` when it is assigned or given to `create()` or
  `get_or_create()` as a field, and `ValueError` naming the value as `[key]`
  when it is an extra. `encode_json()` raises `ValueError`. A body that holds
  such a value nests one level more, and 128 levels is the default of
  `API.max_json_depth`, so what is written can be read back from a server that
  echoes the body. Nothing is sent. `v1.0.0a5` accepted such a value up to
  about 500 levels, and raised a bare `RecursionError` for a deeper one, from
  an assignment too and from `create()` after its `POST`. A read is bounded
  only by `API.max_json_depth`, and by the stack for a field whose type
  contains itself: a field that nests more than 127 levels reads from a
  response whose limit was raised or removed, from `json=`, and from
  `update_from_json()`, and raises `FieldConversionError` naming the field when
  the stack gives out first.
- A conversion's own `RecursionError`, and one from a dataclass's
  `__post_init__`, propagates unchanged, as any other error of a conversion
  that is no `TypeError` or `ValueError` does. Only the walk of a value reports
  one as a value that holds itself or nests too deeply.
- A set or frozenset field writes its items in a fixed order, sorted as JSON
  values, rather than in the set's order, and assigning a set equal to the
  server's sends no update, whatever order the server lists the items in. That
  holds for an optional set and a `NewType` of a set. Equal numbers inside an
  array or object item, as `1` and `1.0`, count as equal when the items are
  ordered and made distinct, and the values are sent as given.
- `json_schema()` describes fields that it gave as `{}`, such as `Decimal`,
  `time`, `int | str`, `dict[str, Any]`, and tuples, and names its dialect,
  JSON Schema 2020-12, in `$schema`, so a schema that a client compared with a
  saved copy changes.
- The schema of a `Flag` or `IntFlag` field is `{"type": "integer"}`, because
  the field reads and writes the combinations of its members, such as `3` for
  `READ | WRITE`, which a list of the single members would reject.
- A field whose annotation resolves and whose own type eazyrest does not
  convert, such as `Counter[str]`, `int | list[int]`, a type alias that refers
  to itself, raises `TypeError` when the class is decorated, naming the field,
  where earlier releases raised `FieldConversionError` when the field was first
  used. A name that is not defined yet, and a member of a `TypedDict`,
  dataclass, `NamedTuple`, still raise when the field is first used.
- A field whose own type is a union with a member that converts, such as
  `str | datetime.datetime`, also inside an optional, a collection, a mapping,
  a fixed-length tuple, or a `NewType`, raises `TypeError` when the class is
  decorated, naming the field, where `v1.0.0a5` raised `FieldConversionError`
  when the field was first used. The model's `conversions` decide which members
  convert, so a subclass whose `conversions` make an inherited field's union
  one that converts is refused when the subclass is decorated. A subclass that
  sets `conversions` and is not decorated raises `TypeError` when it is first
  used, naming the class and saying to decorate it. A union inside a
  `TypedDict`, dataclass, or `NamedTuple` still raises when the field is first
  used.
- A field typed by a dataclass with an init-only field, of type
  `dataclasses.InitVar`, raises `TypeError` when the class is decorated, naming
  the init-only field, where `v1.0.0a5` raised `FieldConversionError` on every
  read, blaming keys that the dataclass does not declare. Make it a field.
- A `uuid.UUID` field that is no key reads only the four spellings that a key
  reads: the hyphenated, compact, braced, and URN forms, in ASCII hex. Any
  other text raises `FieldConversionError`, as a date, a time, a decimal, a
  duration, and a key refuse it. `v1.0.0a5` read whatever `uuid.UUID()` reads,
  so 31 hex digits after a space, a `+`, or an underscore read as a UUID with a
  leading zero. The field writes a `UUID` subclass by its value, in the
  lowercase hyphenated form that a key sends, where `v1.0.0a5` wrote what its
  `str()` printed. A subclass that printed other text sent a value that the
  field could not read, and one that printed the UUID the field held sent
  nothing.
- A set whose items have no hash raises `TypeError` when the class is
  decorated, also for items that are a `NewType` of `list` or `dict`, or a
  `NamedTuple` or a frozen dataclass with a member that has no hash, as a list
  or a dict. `v1.0.0a5` decorated such a set and then refused every item that
  it read. An item without a hash that a set meets at a read, as `set[Any]`
  does for a list, raises `FieldConversionError` with eazyrest's own message,
  `Set items must have a hash, got list`, where Python's own text differs from
  one version to the next.
- An enum, and a `Literal` of its members, is checked while eazyrest's own
  conversion of enums converts it. An entry in `conversions` that is keyed by
  `enum.Enum` replaces that conversion, so its `encode` is no longer called for
  every member when the class is decorated and again when the field is first
  used. `v1.0.0a5` refused every enum field of a model whose entry wrote
  members as objects, and let an entry that refused one member fail at every
  use of the field.
- A conversion's schema with `$schema`, or with a `$defs` at its root that is
  no mapping, raises `TypeError` when the conversion is made, or when
  `json_schema()` calls the function that returns it, as one with `$id` does.
  `v1.0.0a5` accepted both, and `json_schema()` then raised the bare error of
  `dict()`, in words that differ between Python versions, or embedded the
  `$schema` below the root of the model's schema, which JSON Schema 2020-12
  forbids.
- `parse_duration()` reads the letters of a unit only as ASCII letters, with
  the micro sign and the Greek small mu, in either case. `v1.0.0a5` matched the
  unit without regard to case, so U+212A, the Kelvin sign, read as `k`, and
  `"1w"` followed by it was one week. A spelling that read through such a
  letter is refused, as is the Greek capital mu, which read as the small one.
- A type alias whose value is `Annotated[list["datetime.datetime"], "a note"]`
  reads the string in its metadata as written. On Python 3.11 to 3.13, a string
  there that is not an expression, such as `"a note"`, made the alias raise
  `SyntaxError` when a field of it was read. On Python 3.14 and later the alias
  handed its metadata on as a forward reference, not as the string.
- A `NewType` whose supertype holds a string, as in
  `NewType("Stamps", list["datetime.datetime"])`, raises `TypeError` when a
  field of it is read or written, naming the `NewType` and saying to write the
  type itself. Python never resolves such a string, so it stayed a string in
  eazyrest's conversion.
- A mapping that is no `dict`, such as a `UserDict`, given as the JSON of a
  field that holds a collection raises `FieldConversionError`, as a string,
  bytes, or a `dict` does. `v1.0.0a5` read it as a collection of its keys when
  it came from `json=` or `update_from_json()`, and refused it when it was
  assigned or sent in a query. A response holds only `dict` objects, so a read
  of a response is unchanged.
- A field of a `Literal` of enum members reads a JSON value as the member that
  an enum field would read it as. `1.0` is the member whose value is `1`, and
  `1` is the member whose value is `1.0`, where `v1.0.0a5` kept the number as
  it was. A boolean is still no number, so `true` is not the member whose value
  is `1`.
- A value of the form `#/$defs/Name` in the `mapping` of a `discriminator` in a
  conversion's schema must name a definition in the schema's own `$defs`, as a
  `$ref` must, or the conversion raises `TypeError` when it is made, or when
  `json_schema()` calls the function that returns the schema. `v1.0.0a5`
  accepted a name that the schema lacked, and a model's schema then named a
  definition of another conversion that had the same name. A value of another
  form, such as a bare schema name, is left as it is. A tag in a `mapping` that
  is named like a keyword, such as `"$id"`, is a tag and no longer raises.
- A `TypedDict` or `NamedTuple` that is declared inside a function and names
  itself in a string annotation, as in `children: "list[Node]"`, is read, as a
  dataclass declared there already was. `v1.0.0a5` raised
  `FieldConversionError` for it, saying that the name is not defined. A field
  named like a builtin that its annotation names, as in `list: list[int]` of a
  `NamedTuple`, is read too.

#### Other changes

Queries and creation accept an explicit `api=`. Returned objects use that
client for subsequent requests. Collection hooks receive that client as `api=`.
Forward it when calling the base hook, and use it for additional requests from
the hook. `cls.api` continues to return the registered API.

- `API()` and `reset_session()` use the base URL scheme that requests reads
  when mounting a configured adapter. A base URL that requests cannot prepare
  raises `MissingSchema` or `InvalidURL`.
- One request can hold up to 16 MiB of decoded response bodies by default.
  Redirects and authentication challenges share the limit with the final
  response. Set `API.max_response_bytes` to change or disable it. Bounded body
  reads preserve Requests' transport exceptions.
- A request has a five-minute deadline by default. Set `API.total_timeout` to
  change it or to `None` to disable it.
- Response limits also cover intermediate retry bodies and retry delays with
  the adapters that `API` creates. The body of an attempt that a retry discards
  does not count toward the bodies that the request holds.
- JSON in a response may nest arrays and objects 128 levels deep by default.
  Deeper JSON raises `LimitExceeded` for success and error responses alike. Set
  `API.max_json_depth` to change the limit or to `None` to disable it. Decode
  JSON in hooks with `api.json(response)` to apply the same limits.
- Collection queries raise `RedirectError` on a final 3xx status, including
  when automatic redirects were disabled.
- A write or a GET with a body follows no redirect. A returned 3xx raises
  `RedirectError` even with `allow_redirects=True`. Its message names the
  initiating request. The response holds the Location header.
- A GET without a body follows redirects only to the origin of the initiating
  request or an origin in `API.redirect_origins`. A refused redirect raises
  `RedirectError` with the response. Its message omits the target URL.
- A response supplied by a hook retains the name of the initiating request for
  HTTP errors and JSON decoding errors.
- HTTP and JSON decoding errors show the origin and path of a caller URL, with
  a marker for a query. A URL supplied by a server shows only its origin.
- JSON responses use UTF-8 unless they declare UTF-16 or UTF-32, including
  explicit byte orders. Invalid text raises `ResponseShapeError`, as does a
  Content-Type longer than 4 KiB. The client reads the first valid charset
  parameter and ignores other parameters.
- Use `save(full=True)` to replace a record with PUT, including pending changes
  and the other writable fields.
- Declare fields accepted only on writes with `json_object(write_only=...)`.
  They can be created or assigned and stay out of the object's JSON.
- `create(request_options=...)` sets transport options for the POST. Use
  `fields={"request_options": ...}` to send that wire field.
- Query methods accept parameters in `params=`, and `create()` accepts fields
  in `fields=`. A name supplied in a mapping goes to the server even when the
  method uses that name for an option.
- `reset_session()` keeps the session's headers, cookies, and query parameters,
  which 0.9.0 dropped.
- Requests send `Accept: application/json`, where 0.9.0 sent requests' `*/*`.
  Set `api.session.headers["Accept"]` for a server that answers JSON only to
  another type.
- The second positional argument of `API()` is `proxy`, not `pool_connections`.
  Pass connection-pool settings, and other `requests.adapters.HTTPAdapter`
  arguments such as `max_retries=`, as keyword arguments.
- `verify=` takes a CA bundle path as well as a boolean, and a path or `False`
  takes precedence over `REQUESTS_CA_BUNDLE`. `verify=False` no longer
  suppresses urllib3's `InsecureRequestWarning` for the whole process. Filter
  the warning yourself if you accept unverified connections.
- Assigning `API.cookies` replaces the session's cookies rather than merging
  into them. Call `api.cookies.update(jar)` to add cookies.
- `API.put()` sends a PUT request. Using `API` as a context manager closes the
  session on exit.
- Bind an API with `Base.register_api(api)`. A class body that assigns `api`
  raises `TypeError`. If the attribute is assigned after class creation,
  constructing an object, reading its URL, or sending a request raises
  `UsageError`.
- A relative request URI keeps the base path. Remove a repeated base path from
  model collection URLs. Byte URIs are decoded as UTF-8.
- An object URL percent-encodes the primary key. An empty key or a dot segment
  has no URL, and `refresh()` raises `ValueError` for such an object, where
  0.9.0 reset it without an error. The same check runs before `refresh()`
  discards any state. Read `absolute_url` for the fully resolved URL.
- `get_or_create()` applies `defaults` only when creating an object.
- Collection queries can read an envelope or a response header through a model
  hook. Each item is checked when the query reaches it.
- `save()` sends in-place changes to decoded fields. Edit a list or dictionary
  through its field and call `save()` to write the change.
- Repeated reads of a related field share a model instance.
- Editing a list or dictionary read from an ordinary JSON field leaves the
  stored JSON intact until the edit is queued.
- Use `prefetch=` to load related objects by key in bulk.
- `conversions` is a `JSONObject` attribute, so a model with a field of that
  name raises `ValueError` when it is decorated, and a class variable, method,
  or property of that name raises `TypeError` when the class is defined. Give
  the field another attribute name, with `field_map=` to keep its JSON key.
- A model takes a deep copy of the entries in its caller's JSON mapping.
- A model object held by caller JSON raises `TypeError` during construction.
- Pass decorator options such as `pk=` by keyword. Pass the constructor's
  `json=`, `api=`, and `write_mode=` by keyword as well.
- A field that would replace a model attribute, an option that names no
  applicable field, or two fields with one JSON key raise `ValueError`. A field
  default in the class body raises `TypeError`.
- A decorated subclass keeps its inherited fields and primary key. Classes that
  inherit from separate decorated models raise `TypeError`.
- A class attribute that hides an inherited field raises `TypeError` at
  decoration, or on first use of an undecorated subclass.
- Annotate a hook's response as `eazyrest.Response` and its client as
  `eazyrest.Client`. The protocols `Response` and `Request` type the responses
  that `raise_for_response()`, `API.json()`, `merge_response()`, and
  `collection_items_from_response()` receive by what eazyrest guarantees of any
  HTTP library's response. `Client` types the `api` that the collection and
  bulk lookup hooks receive. `API` still returns a `requests.Response`. An
  override annotated `requests.Response` or `API` fails type checking. Cast the
  response to use requests' other members, such as `ok` or `links`.
- `filter()` and `all()` return a `Results` iterator. Its `count` is the size
  of the whole collection when the iterable that the collection hooks return
  has an integer `count` attribute that is not negative, and `None` otherwise.
- A next-page request to the API's origin that is answered with a redirect to
  another origin, when the query's client does not follow redirects, raised
  `PaginationError`, which advised `allow_other_origins=True`, though that
  option would follow nothing. It raises `RedirectError` now. A next-page URL
  that itself names another origin still raises `PaginationError`.
- A `PaginationError` that refuses a redirect from a next-page request to
  another origin names the request by the page's position and the link's
  origin, and quotes no part of the target. A target that requests cannot
  prepare raises the API's `RedirectError`, which quotes none of it, and not a
  `PaginationError` that quoted it.
- A `PaginationError` for a next-page link or a `Link` header link that
  requests cannot prepare or send quotes none of the link, and has no
  `__cause__` or `__context__`, since the error that rejected the link, such as
  one for a port that is not a number, can quote it. This holds also with
  `allow_other_origins=True`. A link to another origin, or to a page already
  read, is named by the page's position and the link's origin alone.
  `Page.next_url` and `Page.previous_url` hold the whole link. A link that is
  not an HTTP or HTTPS URL is not quoted, since its text can read as a user and
  password.
- A redirect or a page link to port 0 of the request's host is refused as a
  redirect or a link to another origin, where `v1.0.0a5` took it for the
  scheme's default port, and the request then failed with a `ConnectionError`
  for port 0.
- A `url=` or a request's URI that is neither `str` nor `bytes` raises
  `TypeError` naming the argument, before any request, from `get_page(url=)`,
  `follow_next_links(url=)`, `resolve_url()`, and every request method of `API`
  and of a view. It raised an `AttributeError` that named nothing. A relative
  `bytes` URI is decoded as UTF-8 and resolved against the base URL, as an
  absolute one is decoded and sent, where it raised `TypeError`.
  `resolve_url()` returns `str` for either.
- A next-page link is followed or refused by the `allow_other_origins` of the
  page that holds it, in `filter()`, `all()`, and `next_page()` alike, as the
  guide says. A `collection_page()` hook that allows other origins for some
  pages only, such as those that its own host served, no longer lets `filter()`
  follow a link from a page that refuses it, and `filter()` now follows a link
  from a page that allows it when only a later page does.
- A link is recorded as read by the URL that the response came from, and not by
  the `url` of the `Page` that a hook returned, so `next_page()` finds a loop
  after the same requests as `filter()` does.
- A redirect is checked against the URL exactly as requests will send it, so a
  `Location` such as `https://api.example.com\@evil.example/` cannot hide
  another host from the origin check.
- A URL whose scheme is not `http` or `https` has no origin, and no origin
  matches anything, not even another URL with none. With an adapter mounted for
  the scheme on `api.session`, a base URL without a host, as in `mock:/`,
  followed every next-page link and redirect of its scheme, whatever host it
  named. A caller's request URL without a host did the same for a redirect.
  Both now refuse them. A base URL of another scheme that names a host, as in
  `mock://api.test/`, refused every next-page link and redirect, its own host's
  included, and still does. `allow_other_origins=True` still lets a next-page
  link of another scheme go, but a redirect of that request is refused.
- A collection size that a hook reports is kept only if it is an integer that
  is no boolean and is not below zero. `filter().count` and `get_page().count`
  are `None` for a hook's -1, `'5'`, `True`, or `5.0`. A `Page` or `Results`
  that you build keeps the count that you give it.
- A traversal reads at most `API.max_pages` pages, 1,000 by default, counting
  the first, and raises `LimitExceeded` rather than stop early, so a server
  that links new pages without end cannot keep a client reading. Set
  `API.max_pages` to change the limit or to `None` to remove it. `max_pages`
  counts only the pages that eazyrest requests, so a `collection_items()` that
  requests its own pages is not bounded by it.
- `max_items` bounds the items that `filter()` and `all()` yield whichever hook
  gave them, so a class that overrides `collection_items()` or
  `collection_items_from_response()` raises `LimitExceeded` for more items, as
  a class with the default hooks does. A result with a size, such as a list,
  raises before `filter()` yields any item.
- A keyed model that declares no `class_url` raises `UsageError` naming the
  class and `class_url`, before any request, from `url`, a read that loads the
  object, `refresh()`, `delete()`, `create()`, and the query methods, where
  `v1.0.0a5` raised an `AttributeError`, which `hasattr()` and `getattr()` with
  a default swallow. `get_page(url=...)` raises it too, where it sent its
  request.
- A class whose `url` returns anything but a `str` raises `TypeError` naming
  the class and `url`, from a field read that loads, `delete()`, `save()`, an
  eager assignment, and `absolute_url`, rather than an `AttributeError` that
  `hasattr()` and `getattr()` with a default would swallow.
- `register_api()` requires an `API`. An `api=` argument accepts an `API` or
  the scoped client passed to a query hook. A test double that implements only
  the `Client` protocol raises `TypeError`.
- Reading an ordinary field whose dotted annotation names a missing attribute
  raises `FieldConversionError` before loading the field. Reading another field
  still works.
- Import model classes and decorators from `eazyrest`. The former
  `eazyrest.eazyrest` module has moved to `eazyrest._models`.
- `eazyrest.__version__` gives the installed package version.
- A decorated subclass that redeclares the key field that it inherits with
  another annotation, such as `id: NewType("AID", int)` or `id: int | None`
  under `id: int`, raises `TypeError` when it is decorated, naming the
  subclass, the field, and the base's annotation as written. A subclass that
  chooses the field as its key again after a base chose another field is
  refused the same way. `v1.0.0a5` decorated it, and a relation to the base
  refused its objects only when they were written. Redeclare the field with the
  base's type, or leave it out.

## New features

- A model without a primary-key field can be read on its own, for example from
  each item of an endpoint with `Entry(json=item)`. Its objects are read-only
  values with the key `None` and no URL. Giving field values to the
  constructor, assigning a field, and calling `save()`, `refresh()`,
  `delete()`, `create()`, or `get_or_create()` raise `UsageError`, and `url`
  raises `ValueError`. Such an object never loads, so reading a field that its
  JSON lacks raises `AttributeError`. To add one, post with the API and build
  the object from the response with `json=`. Using such a model as the type of
  a field, alone or inside an optional, a collection, or a `NewType`, raises
  `TypeError`, when the class is defined or, for a class defined later, when
  the field is first used. Declare nested JSON without a key as a `TypedDict`
  or a dataclass.
- A `repr()` that shows the class and primary key without loading the object.
- Named type aliases, including `typing_extensions.TypeAliasType` and the
  `type` statement.
- `json_schema()`, the JSON schema of what a model reads or writes.
- Conversion tables: a model's `conversions` maps a type to a `Conversion` that
  reads and writes its JSON form, and gives its JSON schema, merged over its
  bases' and the default table, so a shared base model can convert a type of
  its own, such as `IPv4Address`, or replace a default, such as writing
  datetimes as timestamps. `DEFAULT_CONVERSIONS` holds the default table. A
  class checks its table when it is defined, and refuses a key that is a model
  or a type that eazyrest converts itself, such as `int`, whose entry would
  also convert `bool`.
- `encode_json(value, annotation, *, model=None)`, which encodes a request body
  or a query parameter as a field annotated `annotation` writes it, by the
  default conversion table or by `model`'s, for `API.post(json=...)` and the
  other request methods, which send `json=` as it is given.
- A `TypedDict` or `NamedTuple` that is declared inside a function and names
  itself in a string annotation, as in `children: "list[Node]"`, is read, as a
  dataclass declared there already was. `v1.0.0a5` raised
  `FieldConversionError` for it, saying that the name is not defined. A field
  named like a builtin that its annotation names, as in `list: list[int]` of a
  `NamedTuple`, is read too.
- Documentation, with a user guide and a guide to Django REST Framework APIs.
