# Changelog

Development requires Python 3.12 or newer. The package supports Python 3.11 and
newer.

## Migrating from 0.9.0

- The second positional argument of `API()` is `proxy`, not `pool_connections`.
  Pass connection-pool settings, and other `requests.adapters.HTTPAdapter`
  arguments such as `max_retries=`, as keyword arguments.
