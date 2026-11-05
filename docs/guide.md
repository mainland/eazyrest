# User guide

## API client

The `API` class wraps a `requests.Session`, resolves request URLs relative to
`base_url`, applies a default timeout, and raises for HTTP error responses. Its
session sends `Accept: application/json`, so that a server that negotiates
content, such as Django REST Framework's browsable API, answers with JSON.
Change `api.session.headers["Accept"]`, or pass a request's own headers, to ask
for another type.

Pass `proxy=` to send requests through a proxy. The proxy takes precedence over
proxy environment variables such as `HTTPS_PROXY`.

Pass `verify=` the path of a CA bundle to verify certificates against it, or
`verify=False` to disable TLS certificate verification. urllib3 then warns with
an `InsecureRequestWarning` for each request. eazyrest does not suppress the
warning, because a filter applies to the whole process and would hide it for
every other client too. To accept unverified connections everywhere, ignore it
yourself:

```python
import warnings

import urllib3

warnings.filterwarnings(
    "ignore", category=urllib3.exceptions.InsecureRequestWarning
)
```

Either `verify=` setting takes precedence over the `REQUESTS_CA_BUNDLE` and
`CURL_CA_BUNDLE` environment variables. With the default, `verify=True`,
requests uses the bundle that those variables name, if any.
