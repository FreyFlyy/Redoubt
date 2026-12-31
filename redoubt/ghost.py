# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

"""
Ghost mode: cover (dummy) traffic that is indistinguishable from real messages on the wire.

Design:
- Wire level: a dummy is a normal MESSAGE packet (same fields, same ratchet step, same 4096-byte
  padding, same AES-GCM framing, same MESSAGE_ACK). An observer sees exactly the same bytes/shape.
- Receiver level: the payload starts with a private sentinel inside the end-to-end encrypted
  message-layer plaintext (invisible on the wire). The receiver advances the ratchet, ACKs it and
  drops it without storing or showing it.
- Timing: fixed per-contact intervals between scheduled packets (OFF, 10s, 5s, 2s, 1s).
  When a real message is pending, the next scheduled slot sends that message instead of a dummy.
"""

import math
import secrets

BADGE_PREFIX = "GHOST MODE"

# Sentinel is inside the message-layer ciphertext: NUL + SOH make an accidental copy/paste collision
# with normal text realistically impossible.
GHOST_MARKER = "\x00\x01REDOUBT:GHOST:v1:"

# Fixed intervals (seconds) between scheduled packets. 0 means Ghost mode is OFF.
GHOST_INTERVALS = (0, 10, 5, 2, 1)
DEFAULT_GHOST_INTERVAL = 10

TICK_SECONDS = 0.2  # scheduler polling granularity


def build_dummy_payload() -> str:
    """Build the plaintext of a dummy message (recognizable only after message-layer decryption)"""
    return GHOST_MARKER + secrets.token_hex(16)


def is_dummy_payload(text) -> bool:
    """True if a decrypted message is ghost traffic and must be discarded by the receiver"""
    return isinstance(text, str) and text.startswith(GHOST_MARKER)


def normalize_interval(value) -> int | float:
    """Return a valid fixed Ghost interval in seconds, or 0 when Ghost mode is OFF/invalid.

    Booleans are accepted for backward compatibility with the old ON/OFF toggle.
    """
    if isinstance(value, bool):
        return DEFAULT_GHOST_INTERVAL if value else 0
    try:
        interval = float(value)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(interval) or interval <= 0:
        return 0
    for allowed in GHOST_INTERVALS:
        if allowed > 0 and interval == allowed:
            return allowed
    return 0


def next_interval(current) -> int | float:
    """Cycle through OFF -> 10s -> 5s -> 2s -> 1s -> OFF."""
    normalized = normalize_interval(current)
    index = GHOST_INTERVALS.index(normalized)
    return GHOST_INTERVALS[(index + 1) % len(GHOST_INTERVALS)]


def badge_text(interval) -> str:
    """Badge shown in the chat area for an active Ghost interval"""
    normalized = normalize_interval(interval)
    if not normalized:
        return f"{BADGE_PREFIX} OFF"
    return f"{BADGE_PREFIX} {normalized:g}s"
