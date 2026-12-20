# Redoubt v2.3.2-rc.4

## Bug Fixes

### Tests

- CI: the test job now installs the `tor` package and ensures the executable is in `PATH`, so the two live Tor integration tests in `tests/test_tor_manager.py` execute instead of being skipped.

## Compatibility

**Full backward compatibility with 2.3.2-rc.3**
