# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""Tests for Ghost mode: wire-identical dummy traffic, receiver discard and per-contact UI intervals."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from sqlcipher3 import dbapi2 as sqlcipher
from test_network_integration import Peer, connect, send_and_wait, wait_for
from textual.widgets import Static

from redoubt import crypto, ghost, network, ui
from redoubt import identity as idmod
from redoubt import protocol as proto
from redoubt import storage as st

FP1, FP2 = "1" * 64, "2" * 64


@pytest.fixture
def peers(tmp_path, fast_kdf):
    a, b = Peer(tmp_path, "alice"), Peer(tmp_path, "bob")
    a.add_contact(b)
    b.add_contact(a)
    yield a, b
    a.close()
    b.close()


## ---------------------------------------------------------------- unit: marker and fixed intervals


def test_dummy_marker_roundtrip_and_collision_safety():
    payload = ghost.build_dummy_payload()
    assert ghost.is_dummy_payload(payload)
    assert not ghost.is_dummy_payload("hello")
    assert not ghost.is_dummy_payload("")
    assert not ghost.is_dummy_payload(None)
    assert not ghost.is_dummy_payload(ghost.GHOST_MARKER[:-1])


def test_fixed_intervals_cycle_and_validation():
    assert ghost.GHOST_INTERVALS == (0, 10, 5, 2, 1)
    assert ghost.normalize_interval(0) == 0
    assert ghost.normalize_interval(10) == 10
    assert ghost.normalize_interval(5) == 5
    assert ghost.normalize_interval(2) == 2
    assert ghost.normalize_interval(1) == 1
    assert ghost.normalize_interval(3) == 0  # not one of the allowed fixed intervals
    assert ghost.normalize_interval(-1) == 0
    assert ghost.normalize_interval("bad") == 0
    assert ghost.normalize_interval(float("nan")) == 0
    # Backward compatibility with the old bool toggle
    assert ghost.normalize_interval(True) == 10
    assert ghost.normalize_interval(False) == 0

    assert ghost.next_interval(0) == 10
    assert ghost.next_interval(10) == 5
    assert ghost.next_interval(5) == 2
    assert ghost.next_interval(2) == 1
    assert ghost.next_interval(1) == 0
    assert ghost.next_interval(99) == 10

    assert ghost.badge_text(10) == "GHOST MODE 10s"
    assert ghost.badge_text(1) == "GHOST MODE 1s"
    assert ghost.badge_text(0) == "GHOST MODE OFF"


## ---------------------------------------------------------------- storage persistence


def test_storage_ghost_interval_is_per_contact_and_deleted_with_contact(tmp_path, vault_key):
    db = st.Storage(vault_key, str(tmp_path / "ghost.db"))
    try:
        db.add_contact(FP1, "Bob", "10.0.0.1", 60717, "k")
        db.add_contact(FP2, "Alice", "10.0.0.2", 60717, "k")
        assert not db.is_ghost_mode(FP1)
        assert db.get_ghost_interval(FP1) == 0

        db.set_ghost_interval(FP1, 10)
        assert db.get_ghost_interval(FP1) == 10
        assert db.is_ghost_mode(FP1) and not db.is_ghost_mode(FP2)
        assert db.list_ghost_contacts() == {FP1}

        db.set_ghost_interval(FP1, 2)
        assert db.get_ghost_interval(FP1) == 2
        assert db.list_ghost_contacts() == {FP1}

        db.set_ghost_interval(FP1, 0)
        assert db.get_ghost_interval(FP1) == 0
        assert db.list_ghost_contacts() == set()

        db.set_ghost_interval(FP1, 5)
        db.set_ghost_interval(FP2, 1)
        db.delete_contact(FP1)
        assert not db.is_ghost_mode(FP1)
        assert db.list_ghost_contacts() == {FP2}
        assert db.get_ghost_interval(FP2) == 1

        # Old bool API still maps to ON (10s) / OFF
        db.set_ghost_mode(FP1, True)
        assert db.get_ghost_interval(FP1) == 10
        db.set_ghost_mode(FP1, False)
        assert db.get_ghost_interval(FP1) == 0
    finally:
        db.close()


def test_storage_migrates_old_ghost_contacts_table(tmp_path, vault_key):
    db_path = str(tmp_path / "old-ghost.db")
    db_key = crypto.derive_subkey(vault_key, crypto.VAULT_KEY_DATABASE_LABEL)
    conn = sqlcipher.connect(db_path)
    try:
        conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
        conn.execute("CREATE TABLE ghost_contacts (contact_fingerprint TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO ghost_contacts (contact_fingerprint) VALUES (?)", (FP1,))
        conn.commit()
    finally:
        conn.close()

    db = st.Storage(vault_key, db_path)
    try:
        assert db.get_ghost_interval(FP1) == 10
        assert db.list_ghost_contacts() == {FP1}
    finally:
        db.close()


## ---------------------------------------------------------------- network integration


def _fast_ghost(monkeypatch):
    monkeypatch.setattr(ghost, "GHOST_INTERVALS", (0, 0.05, 0.02, 0.01, 0.005))
    monkeypatch.setattr(ghost, "TICK_SECONDS", 0.005)


def test_ghost_traffic_is_wire_identical_dropped_by_receiver_and_acked(peers, monkeypatch):
    a, b = peers
    _fast_ghost(monkeypatch)

    sa, sb = connect(a, b)
    sent_packets = []
    original_send = sa.send

    def capture(packet):
        sent_packets.append(packet)
        return original_send(packet)

    sa.send = capture
    deleted_outbox = []
    original_delete = a.storage.delete_outbox

    def capture_delete(msg_id):
        deleted_outbox.append(msg_id)
        return original_delete(msg_id)

    a.storage.delete_outbox = capture_delete

    # Enable Ghost mode only on A->B: A emits dummy MESSAGEs, B must drop them silently but ACK them.
    a.net.set_ghost_interval(b.fp, 0.05)
    assert wait_for(lambda: len(sent_packets) >= 1 and len(sb.seen_msg_ids) >= 1, 5)

    dummy_packet = next(p for p in sent_packets if p["type"] == "MESSAGE")
    assert set(dummy_packet) == {
        "type",
        "id",
        "sender",
        "timestamp",
        "chain_index",
        "dh",
        "pn",
        "nonce",
        "ciphertext",
        "padding",
    }
    # Same fixed padded packet size and frame size as every real packet
    assert len(json.dumps(dummy_packet, separators=(",", ":"))) == proto.PACKET_PADDING_BLOCK
    assert len(proto.frame(dummy_packet, sa.wire_key)) == 4 + proto.MAX_FRAME_SIZE

    assert wait_for(lambda: not a.net.pending_acks, 5)  # dummy got its ACK and was cleaned up
    assert dummy_packet["id"] not in sa.sent_msg_ids
    assert deleted_outbox == []  # dummy ACK must not touch the outbox
    assert b.received == []  # receiver dropped it
    assert a.acked == []  # UI ack callback suppressed for dummies
    assert not any("ack:" in msg for _, msg in a.statusbar)
    assert b.storage.get_history(a.fp) == []
    assert a.storage.get_history(b.fp) == []

    # Toggle off and verify a real message still works on the same ratchet and looks the same on the wire
    a.net.set_ghost_interval(b.fp, 0)
    sent_packets.clear()
    mid = send_and_wait(a, b, "real message")
    assert mid in deleted_outbox
    real_packet = next(p for p in sent_packets if p["type"] == "MESSAGE" and p["id"] == mid)
    assert set(real_packet) == set(dummy_packet)
    assert len(json.dumps(real_packet, separators=(",", ":"))) == proto.PACKET_PADDING_BLOCK
    assert len(proto.frame(real_packet, sa.wire_key)) == 4 + proto.MAX_FRAME_SIZE
    assert b.received == [(a.fp, "real message")]
    assert [m["text"] for m in b.storage.get_history(a.fp)] == ["real message"]


def test_pending_message_is_sent_instead_of_ghost_at_next_slot(peers, monkeypatch):
    a, b = peers
    monkeypatch.setattr(ghost, "GHOST_INTERVALS", (0, 0.5, 0.2, 0.1, 0.05))
    monkeypatch.setattr(ghost, "TICK_SECONDS", 0.005)

    sa, _sb = connect(a, b)
    sent_packets = []
    original_send = sa.send

    def capture(packet):
        sent_packets.append(packet)
        return original_send(packet)

    sa.send = capture

    a.net.set_ghost_interval(b.fp, 0.5)
    mid = a.net.send_text(b.fp, "pending real")
    assert a.storage.has_pending(b.fp)
    assert not [p for p in sent_packets if p["type"] == "MESSAGE"]  # waits for the next Ghost slot

    assert wait_for(lambda: b.received == [(a.fp, "pending real")], 5)
    assert wait_for(lambda: mid in a.acked, 5)
    a.net.set_ghost_interval(b.fp, 0)

    first_message = next(p for p in sent_packets if p["type"] == "MESSAGE")
    assert first_message["id"] == mid


def test_ghost_mode_does_not_send_while_peer_offline_and_cleans_on_drop(peers, monkeypatch):
    a, b = peers
    _fast_ghost(monkeypatch)

    a.net.set_ghost_interval(b.fp, 0.05)  # no live session: nothing must be queued/sent
    time.sleep(0.15)
    assert not a.storage.has_pending(b.fp)
    assert a.storage.get_history(b.fp) == []
    with a.net._ghost_lock:
        assert b.fp in a.net._ghost_enabled
        assert a.net._ghost_intervals[b.fp] == 0.05

    a.net.drop_contact(b.fp)
    with a.net._ghost_lock:
        assert b.fp not in a.net._ghost_enabled
        assert b.fp not in a.net._ghost_next
        assert b.fp not in a.net._ghost_intervals
        assert b.fp not in a.net._ghost_flush_inflight


def test_ghost_emits_repeated_dummy_packets_at_fixed_interval(peers, monkeypatch):
    a, b = peers
    _fast_ghost(monkeypatch)
    monkeypatch.setattr(network, "MAX_SEEN_DUMMY_IDS", 3)

    sa, sb = connect(a, b)
    sent_ids = []
    original_send = sa.send

    def capture(packet):
        if packet["type"] == "MESSAGE":
            sent_ids.append(packet["id"])
        return original_send(packet)

    sa.send = capture

    a.net.set_ghost_interval(b.fp, 0.05)
    assert wait_for(lambda: len(sent_ids) >= 5, 5)
    a.net.set_ghost_interval(b.fp, 0)

    assert len(set(sent_ids)) >= 5
    assert not sa.sent_msg_ids  # dummy ids are not tracked as sent outbox messages
    assert len(sb.seen_msg_ids) <= 3  # dummy dedup history is bounded
    assert len(sb._seen_dummy_ids) <= 3
    assert b.received == []


def test_requeue_unacked_ignores_dummy_without_expected_entry(peers):
    a, b = peers
    dummy_entry = {"contact_id": b.fp, "dummy": True}
    with a.net.pending_acks_lock:
        a.net.pending_acks["dummy-id"] = dummy_entry
    a.statusbar.clear()

    a.net._requeue_unacked("dummy-id", b.fp)

    with a.net.pending_acks_lock:
        assert "dummy-id" not in a.net.pending_acks
    assert not any("connection lost" in msg for _, msg in a.statusbar)


def test_multiple_pending_messages_use_separate_ghost_slots(peers, monkeypatch):
    a, b = peers
    monkeypatch.setattr(ghost, "GHOST_INTERVALS", (0, 0.6, 0.2, 0.1, 0.05))
    monkeypatch.setattr(ghost, "TICK_SECONDS", 0.005)

    connect(a, b)
    a.net.set_ghost_interval(b.fp, 0.6)
    a.net.send_text(b.fp, "one")
    a.net.send_text(b.fp, "two")

    assert wait_for(lambda: len(b.received) == 1, 5)
    assert b.received[0][1] == "one"
    assert not any(text == "two" for _, text in b.received)

    assert wait_for(lambda: len(b.received) == 2, 5)
    assert [text for _, text in b.received] == ["one", "two"]
    a.net.set_ghost_interval(b.fp, 0)


def test_disabling_ghost_flushes_pending_message(peers, monkeypatch):
    a, b = peers
    monkeypatch.setattr(ghost, "GHOST_INTERVALS", (0, 0.6, 0.2, 0.1, 0.05))
    monkeypatch.setattr(ghost, "TICK_SECONDS", 0.005)

    sa, _sb = connect(a, b)
    sent_ids = []
    original_send = sa.send

    def capture(packet):
        if packet["type"] == "MESSAGE":
            sent_ids.append(packet["id"])
        return original_send(packet)

    sa.send = capture

    a.net.set_ghost_interval(b.fp, 0.6)
    mid = a.net.send_text(b.fp, "queued")
    assert sent_ids == []

    a.net.set_ghost_interval(b.fp, 0)
    assert wait_for(lambda: b.received == [(a.fp, "queued")], 5)
    assert sent_ids == [mid]


## ---------------------------------------------------------------- UI cycle / badge / persistence


class GhostFakeNet:
    on_message = on_status = on_ack = on_statusbar_message = None

    def __init__(self):
        self.ghost_calls = []

    def set_ghost_interval(self, contact_id, interval):
        self.ghost_calls.append((contact_id, interval))


def _card():
    raw = crypto.public_key_to_raw(crypto.generate_x25519_keypair().public_key())
    return proto.b64(raw), crypto.fingerprint_of(raw)


def test_ui_ctrl_g_cycles_intervals_badge_per_contact_and_restore_on_restart(tmp_path, vault_key):
    ident = idmod.Identity(crypto.generate_x25519_keypair(), vault_key)
    store = st.Storage(vault_key, str(tmp_path / "ui-ghost.db"))
    pub1, fp1 = _card()
    pub2, fp2 = _card()
    store.add_contact(fp1, "Bob", "10.0.0.1", 60717, pub1)
    store.add_contact(fp2, "Alice", "10.0.0.2", 60717, pub2)

    async def settle(pilot):
        for _ in range(6):
            await pilot.pause(0.05)

    async def go():
        net = GhostFakeNet()
        app = ui.RedoubtApp(ident, store, net)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot)
            badge = app.query_one("#ghost_badge", Static)

            # No contact selected: toggle does nothing and tells the user
            app.action_toggle_ghost()
            await settle(pilot)
            assert "Select a contact" in str(app.query_one("#statusbar", Static).render())
            assert net.ghost_calls == []
            assert badge.styles.display == "none"

            # Select Bob and cycle ctrl+G through OFF -> 10 -> 5 -> 2 -> 1 -> OFF
            app.on_list_view_selected(SimpleNamespace(item=app._items[fp1]))
            await settle(pilot)
            assert badge.styles.display == "none"
            expected = [(10, "GHOST MODE 10s"), (5, "GHOST MODE 5s"), (2, "GHOST MODE 2s"), (1, "GHOST MODE 1s")]
            for interval, label in expected:
                await pilot.press("ctrl+g")
                await settle(pilot)
                assert store.get_ghost_interval(fp1) == interval
                assert net.ghost_calls[-1] == (fp1, interval)
                assert badge.styles.display == "block"
                assert str(badge.render()) == label
                assert f"{interval}s" in str(app.query_one("#statusbar", Static).render()).lower()

            await pilot.press("ctrl+g")
            await settle(pilot)
            assert store.get_ghost_interval(fp1) == 0
            assert net.ghost_calls[-1] == (fp1, 0)
            assert badge.styles.display == "none"

            # Switching to Alice: badge hidden, Alice OFF independently
            app.on_list_view_selected(SimpleNamespace(item=app._items[fp2]))
            await settle(pilot)
            assert badge.styles.display == "none"
            assert store.get_ghost_interval(fp2) == 0

            app.action_toggle_ghost()
            await settle(pilot)
            assert store.get_ghost_interval(fp2) == 10
            assert net.ghost_calls[-1] == (fp2, 10)
            assert badge.styles.display == "block"
            assert str(badge.render()) == "GHOST MODE 10s"

            # Set Bob to 2s and Alice to 10s for the restart check
            app.on_list_view_selected(SimpleNamespace(item=app._items[fp1]))
            await settle(pilot)
            for _ in range(3):  # 0 -> 10 -> 5 -> 2
                app.action_toggle_ghost()
                await settle(pilot)
            assert store.get_ghost_interval(fp1) == 2
            assert store.get_ghost_interval(fp2) == 10

        # Restart with the same storage: enabled contacts and their intervals are restored
        net2 = GhostFakeNet()
        app2 = ui.RedoubtApp(ident, store, net2)
        async with app2.run_test(size=(120, 50)) as pilot:
            await settle(pilot)
            assert set(net2.ghost_calls) == {(fp1, 2), (fp2, 10)}
            app2.on_list_view_selected(SimpleNamespace(item=app2._items[fp1]))
            await settle(pilot)
            assert app2.query_one("#ghost_badge", Static).styles.display == "block"
            assert str(app2.query_one("#ghost_badge", Static).render()) == "GHOST MODE 2s"

    try:
        asyncio.run(go())
    finally:
        store.close()
        ident.wipe()
