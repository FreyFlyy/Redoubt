# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""Atheris fuzz target for text-based parsers."""

import sys

import atheris

from redoubt import contact_validation, onion, protocol, tor_manager, update_check


def test_one_input(data: bytes) -> None:
    """Run arbitrary text through the pure parser helpers."""
    fdp = atheris.FuzzedDataProvider(data)
    text = fdp.ConsumeUnicodeNoSurrogates(fdp.remaining_bytes())

    for parser in (
        onion.parse_onion_address,
        contact_validation.parse_peer_address,
        tor_manager.parse_tor_version,
        tor_manager.parse_bootstrap,
        tor_manager.parse_socks_listener,
        tor_manager.parse_os_release,
        update_check.parse_version,
    ):
        try:
            parser(text)
        except (ValueError, update_check.UpdateCheckError):
            pass

    try:
        protocol.unb64(text)
    except (TypeError, ValueError):
        pass

    try:
        tor_manager.parse_hs_desc_uploaded(text, "a" * 56)
    except (ValueError, update_check.UpdateCheckError):
        pass


if __name__ == "__main__":
    atheris.instrument_all()
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()
