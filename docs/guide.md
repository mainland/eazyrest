# User guide

## API client

The `API` class wraps a `requests.Session`, resolves request URLs relative to
`base_url`, applies a default timeout, and raises for HTTP error responses. Its
session sends `Accept: application/json`, so that a server that negotiates
content, such as Django REST Framework's browsable API, answers with JSON.
Change `api.session.headers["Accept"]`, or pass a request's own headers, to ask
for another type.
