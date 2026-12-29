# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
import os
import subprocess
import sys

import pytest

from redoubt import secure_memory as sm


def test_zero_bytearray():
    b = bytearray(b"\x01\x02\x03")
    sm.zero_bytearray(b)
    assert b == bytearray(3)


def test_zero_bytearray_rejects_immutable():
    with pytest.raises(TypeError):
        sm.zero_bytearray(b"abc")


def test_securebuffer_accepts_only_int_bytes_bytearray():
    with pytest.raises(TypeError):
        sm.SecureBuffer("string")
    assert bytes(sm.SecureBuffer(bytearray(b"\x01\x02"))) == b"\x01\x02"


def test_securebuffer_enter_after_zero_raises():
    sb = sm.SecureBuffer(b"\xaa" * 8)
    sb.zero()
    with pytest.raises(ValueError), sb:
        pass


def test_lock_memory_without_any_backend_does_not_crash(monkeypatch):
    monkeypatch.setattr(sm, "_libc", None)
    monkeypatch.setattr(sm, "_k32", None)
    assert sm._lock_memory(0, 1) == (False, 0)
    sm._unlock_memory(0, 1)  # no-op, must not raise


def test_securebuffer_lifecycle():
    sb = sm.SecureBuffer(b"\xaa" * 32)
    assert len(sb) == 32
    assert bytes(sb) == b"\xaa" * 32
    view = sb.view()
    sb.zero()
    assert view == bytearray(32)  # zeroed in place, not just dereferenced
    with pytest.raises(ValueError):
        sb.view()
    with pytest.raises(ValueError):
        bytes(sb)
    sb.zero()  # idempotent


def test_securebuffer_context_manager_zeroes():
    with sm.SecureBuffer(b"\xff" * 16) as buf:
        assert buf == bytearray(b"\xff" * 16)
    assert buf == bytearray(16)


def test_securebuffer_from_size():
    assert bytes(sm.SecureBuffer(8)) == bytes(8)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
def test_disable_core_dumps():
    # setrlimit lowers the HARD limit too, which an unprivileged process can never raise again: run it in a child
    # process so the whole pytest session does not keep RLIMIT_CORE=(0, 0)
    code = (
        "import resource;from redoubt import secure_memory as sm;sm.disable_core_dumps();"
        "print(resource.getrlimit(resource.RLIMIT_CORE))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        check=False,
    ).stdout.strip()
    assert out == "(0, 0)"
