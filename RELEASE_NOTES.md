# Redoubt v2.3.1-rc.2

## Test fixes

- `tests/test_network_integration.py`: the `Peer` test helper now retries with a fresh port (up to 5 attempts) when binding its listener fails with `EADDRINUSE`. `free_port()` releases the port before the listener binds it, so another process could take it in between and make the `peers` fixture fail at setup (`OSError: [Errno 98] Address already in use`). The retry only applies when the helper picked the port itself; an explicit port still fails loudly.
- `tests/test_app.py`: the `--version` test compares against `redoubt.__version__` instead of a hard-coded `redoubt 2.3.x` string, so it no longer fails at every version bump.
