# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""Atheris fuzz target for the JSON packet parser and validator."""

import json
import sys

import atheris

from redoubt import protocol


def test_one_input(data: bytes) -> None:
    """Parse arbitrary bytes as a JSON packet and validate it."""
    try:
        packet = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return

    try:
        protocol.validate_packet(packet)
    except protocol.InvalidPacket:
        return
    # Any other exception (TypeError, KeyError, ...) is a parser bug and must
    # fail the fuzz run instead of being swallowed.


if __name__ == "__main__":
    atheris.instrument_all()
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()
