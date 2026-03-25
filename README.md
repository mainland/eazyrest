# eazyrest

`eazyrest` is a small library for consuming REST APIs with less boilerplate. It
combines a session-based API client with a lightweight, type-directed JSON
object mapping layer that models REST resources as typed Python classes.

## Installation

```bash
pip install eazyrest
```

Requires Python 3.11+.

## Example

The example uses the public REST demo API available at
[https://jsonplaceholder.typicode.com/](https://jsonplaceholder.typicode.com/).

```python
from eazyrest import API, JSONObject, json_object

demo_api = API("https://jsonplaceholder.typicode.com/")

class JSONPlaceholderObject(JSONObject):
  """A JSON object from the JSONPlaceholder API"""
  pass

# Register the JSONPlaceholder API for this model and its subclasses
JSONPlaceholderObject.register_api(demo_api)

@json_object
class User(JSONPlaceholderObject):
  """Represents one user object from JSONPlaceholder API."""
  class_url = "/users/"

  id: int
  name: str
  username: str
  email: str
  address: dict
  phone: str
  website: str
  company: dict

  def __str__(self):
      return self.name

@json_object(field_map={'user': 'userId'})
class Todo(JSONPlaceholderObject):
  """Represents one Todo object from JSONPlaceholder API."""
  class_url = "/todos/"

  id: int
  user: User
  title: str
  completed: bool

# Load one object by primary key (GET /todos/1/)
todo = Todo(id=1)
print(todo.title, todo.completed)

# Demonstrate loading of related object
print(todo.user)

# Query a collection (GET /todos/?userId=1)
todos_for_user_1 = list(Todo.filter(userId=1))
print(len(todos_for_user_1))

# Access typed fields
first = todos_for_user_1[0]
print(first.id, first.user.id, first.user, first.title)
```

## License

MIT. See `LICENSE`.

## Development

Use Python 3.12 or newer to run the development checks. Install the locked
tools with `uv sync --locked`. Run `.venv/bin/tox` for the test matrix, hooks,
and documentation.

### Publishing

Releases are published by `.github/workflows/release.yml`, not from a
workstation. Pushing a tag such as `v1.0.0` builds the distributions from the
tag, checks that their version matches it, tests the wheel on the oldest and
newest Python, and publishes them to TestPyPI and then, once a maintainer
approves the `pypi` environment, to PyPI. In a fresh workflow run, both
publications use the same build artifact. Rerunning the whole workflow rebuilds
the distributions. TestPyPI skips files that already exist, and the PyPI job
uses the rebuilt files. Publishing uses PyPI's trusted publishing, so no API
token is stored, and it uploads attestations of the files' origin. Before the
first release, register the workflow as a trusted publisher on TestPyPI and
PyPI, with the environments `testpypi` and `pypi`, and require approval for
`pypi` in the repository's environment settings.

A file uploaded to PyPI can never be replaced, so tag only a clean, tested
commit, and consider publishing a release candidate, such as `v1.0.0rc1`,
first.

Use annotated release tags, for example
`git tag -a v1.0.0rc1 -m "Release 1.0.0rc1"`. Tags have three numeric
components, optionally followed by `aN`, `bN`, `rcN`, or `.postN`, with no
leading zeros. The workflow rejects local and development versions before
building. It uses the triggering tag's validated version even if another tag
names the same commit.
