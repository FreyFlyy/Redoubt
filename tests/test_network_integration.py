"""
End-to-end test: two real NetworkManager instances talking over localhost
(authenticated wire key -> handshake -> ratchet -> MESSAGE/MESSAGE_ACK -> outbox cleanup).
"""

import errno
import os
import socket
import threading
import time
import types

import pytest

from redoubt import (
    crypto,
    network,
    ratelimit,
)
from redoubt import identity as idmod
from redoubt import protocol as proto
from redoubt import ratchet as ratchet_mod
from redoubt import storage as st


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_for(cond, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Peer:
    def __init__(self, tmp_path, name, port=None, listen=True):
        self.name = name
        key = crypto.generate_x25519_keypair()
        self.ident = idmod.Identity(key, bytes(range(32)))
        self.storage = st.Storage(self.ident.vault_key, str(tmp_path / f"{name}.db"))
        self.received = []
        self.acked = []
        self.status = []
        self.statusbar = []
        self.net = network.NetworkManager(
            self.ident,
            self.storage,
            on_message=lambda fp, text, ts: self.received.append((fp, text)),
            on_ack=lambda fp, mid: self.acked.append(mid),
            on_status=lambda fp, st_: self.status.append((fp, st_)),
            on_statusbar_message=lambda fp, msg: self.statusbar.append((fp, msg)),
        )
        self.port = port or free_port()
        if listen:
            for attempt in range(5):
                try:
                    self.net.start_listener(port=self.port)
                    break
                except OSError as e:
                    # free_port() frees the port before we bind it: another process can grab it in between.
                    # Only retry with a fresh port when we picked it ourselves.
                    if port or e.errno != errno.EADDRINUSE or attempt == 4:
                        raise
                    self.port = free_port()

    @property
    def fp(self):
        return self.ident.fingerprint

    def texts(self):
        return [t for _, t in self.received]

    def contact_of(self, other):
        return self.storage.get_contact(other.fp)

    def add_contact(self, other):
        pub_b64 = proto.b64(other.ident.public_key_raw)
        self.storage.add_contact(
            other.ident.fingerprint, other.name, "127.0.0.1", other.port, pub_b64
        )

    def close(self):
        self.net.stop()
        try:
            self.storage.close()
        except Exception:  # noqa: BLE001, S110 - cleanup must not mask the test result
            pass


def connect(a, b, timeout=10):
    """Open a session a -> b and wait until BOTH ends have it installed and alive. Returns (a's session, b's session)"""
    sa = a.net._get_or_connect(a.contact_of(b))
    assert wait_for(
        lambda: b.net.sessions.get(a.fp) is not None and b.net.sessions[a.fp].alive,
        timeout,
    )
    return sa, b.net.sessions[a.fp]


def no_sessions(*peers):
    return all(not p.net.sessions for p in peers)


def drop_session(peer, other):
    """Abruptly kill the TCP connection from `peer`'s side"""
    s = peer.net.sessions[other.fp]
    try:
        s.sock.shutdown(
            socket.SHUT_RDWR
        )  # close() alone would NOT send a FIN while another thread is blocked in recv()
    except OSError:
        pass
    s.sock.close()


def send_and_wait(src, dst, text, timeout=15):
    n = len(dst.received)
    mid = src.net.send_text(dst.fp, text)
    assert wait_for(
        lambda: len(dst.received) > n and dst.received[-1][1] == text, timeout
    ), f"{text!r} not delivered"
    assert wait_for(lambda: mid in src.acked, timeout), f"{text!r} not acked"
    return mid


def lose_first_transmission(session, msg_ids):
    """Make `session` silently lose the FIRST transmission of each given message id (retransmissions pass)"""
    pending = set(msg_ids)
    original = session.send

    def lossy(packet):
        if packet.get("type") == "MESSAGE" and packet["id"] in pending:
            pending.discard(packet["id"])
            return  # lost on the wire
        return original(packet)

    session.send = lossy


@pytest.fixture
def fast_retransmit(monkeypatch):
    monkeypatch.setattr(network, "INITIAL_RTO", 0.3)
    monkeypatch.setattr(network, "ACK_WATCHDOG_INTERVAL", 0.1)


@pytest.fixture
def peers(tmp_path, fast_kdf):
    a, b = Peer(tmp_path, "alice"), Peer(tmp_path, "bob")
    a.add_contact(b)
    b.add_contact(a)
    yield a, b
    a.close()
    b.close()


def test_message_delivery_ack_and_reply(peers):
    a, b = peers
    mid = a.net.send_text(b.ident.fingerprint, "ciao bob")
    assert wait_for(lambda: b.received), "message not delivered"
    assert b.received[0] == (a.ident.fingerprint, "ciao bob")
    assert wait_for(lambda: mid in a.acked), "ACK not received"
    assert not a.storage.has_pending(b.ident.fingerprint)  # outbox cleaned after ACK
    assert b.storage.get_history(a.ident.fingerprint)[0]["text"] == "ciao bob"

    b.net.send_text(a.ident.fingerprint, "ciao alice")
    assert wait_for(lambda: a.received)
    assert a.received[0][1] == "ciao alice"


def test_many_messages_keep_ratchet_in_sync_and_ordered(peers):
    a, b = peers
    texts = [f"msg-{i}" for i in range(15)]
    for t in texts:
        a.net.send_text(b.ident.fingerprint, t)
    assert wait_for(lambda: len(b.received) == len(texts)), (
        f"got {len(b.received)}/{len(texts)}"
    )
    assert sorted(t for _, t in b.received) == sorted(texts)
    assert wait_for(lambda: not a.storage.has_pending(b.ident.fingerprint))


def test_unknown_peer_is_refused(tmp_path, fast_kdf):
    a, b = Peer(tmp_path, "alice"), Peer(tmp_path, "bob")
    try:
        a.add_contact(b)  # bob does NOT know alice
        a.net.send_text(b.ident.fingerprint, "hi")
        time.sleep(2.0)
        assert b.received == []
        assert b.storage.list_contacts() == []
    finally:
        a.close()
        b.close()


def test_wrong_pinned_key_never_delivers(tmp_path, fast_kdf):
    """Alice has the WRONG public key for Bob's address: nothing may be delivered."""
    a, b, mallory = (
        Peer(tmp_path, "alice"),
        Peer(tmp_path, "bob"),
        Peer(tmp_path, "mallory"),
    )
    try:
        b.add_contact(a)
        # alice believes "bob" at bob's port has mallory's key
        a.storage.add_contact(
            mallory.ident.fingerprint,
            "bob?",
            "127.0.0.1",
            b.port,
            proto.b64(mallory.ident.public_key_raw),
        )
        a.net.send_text(mallory.ident.fingerprint, "secret for mallory-key")
        time.sleep(2.0)
        assert b.received == [] and mallory.received == []
    finally:
        for x in (a, b, mallory):
            x.close()


## ======================================================================= Session (no network)


def _ratchet_pair():
    a, b = crypto.generate_x25519_keypair(), crypto.generate_x25519_keypair()
    ra, rb = (
        crypto.public_key_to_raw(a.public_key()),
        crypto.public_key_to_raw(b.public_key()),
    )
    root = os.urandom(32)
    return ratchet_mod.DoubleRatchet.initiator(
        root, a, rb
    ), ratchet_mod.DoubleRatchet.responder(root, b, ra)


def _session(fp="a" * 64):
    sa, sb = socket.socketpair()
    key = os.urandom(32)
    return network.Session(sa, fp, _ratchet_pair()[0], key), sb, key


def test_session_initial_state():
    s, other, _ = _session()
    try:
        assert s.alive and s.srtt is None and s.current_rto() == network.INITIAL_RTO
        assert not s.seen_msg_ids
    finally:
        s.sock.close()
        other.close()


def test_session_rtt_first_sample_follows_jacobson():
    s, other, _ = _session()
    try:
        s.update_rtt(0.4)
        assert s.srtt == pytest.approx(0.4) and s.rttvar == pytest.approx(0.2)
        assert s.current_rto() == pytest.approx(0.4 + 4 * 0.2)
        s.update_rtt(0.8)
        rttvar = 0.75 * 0.2 + 0.25 * abs(0.4 - 0.8)
        srtt = 0.875 * 0.4 + 0.125 * 0.8
        assert s.rttvar == pytest.approx(rttvar) and s.srtt == pytest.approx(srtt)
        assert s.current_rto() == pytest.approx(srtt + 4 * rttvar)
    finally:
        s.sock.close()
        other.close()


def test_session_rto_is_clamped():
    s, other, _ = _session()
    try:
        s.update_rtt(0.0001)
        assert s.current_rto() == network.RTO_MIN
        s2, other2, _ = _session()
        s2.update_rtt(10_000)
        assert s2.current_rto() == network.RTO_MAX
        s2.sock.close()
        other2.close()
    finally:
        s.sock.close()
        other.close()


def test_session_send_produces_a_wire_frame_readable_with_the_wire_key():
    s, other, key = _session()
    try:
        s.send(proto.add_padding(proto.build_close("c" * 64)))
        pkt, length = proto.read_packet(other, key)
        assert pkt["type"] == "CLOSE" and length == proto.MAX_FRAME_SIZE
    finally:
        s.sock.close()
        other.close()


def test_session_concurrent_sends_never_interleave_frames():
    s, other, key = _session()
    n_threads, per_thread = 8, 25
    errors = []

    def writer(tid):
        try:
            for i in range(per_thread):
                s.send(
                    proto.add_padding(proto.build_message_ack(f"{tid}-{i}", "c" * 64))
                )
        except Exception as e:  # noqa: BLE001  # pragma: no cover
            errors.append(e)

    ts = [threading.Thread(target=writer, args=(t,)) for t in range(n_threads)]
    for t in ts:
        t.start()
    seen = set()
    for _ in range(n_threads * per_thread):
        pkt, _ = proto.read_packet(other, key)
        seen.add(pkt["id"])
    for t in ts:
        t.join()
    s.sock.close()
    other.close()
    assert not errors and len(seen) == n_threads * per_thread


def test_session_next_send_key_advances_and_destroy_blocks_it():
    s, other, _ = _session()
    try:
        (mk0, h0), (mk1, h1) = s.next_send_key(), s.next_send_key()
        assert (h0.n, h1.n) == (0, 1) and mk0 != mk1 and h0.dh == h1.dh
        s.destroy()
        assert s.ratchet._destroyed
        with pytest.raises(ratchet_mod.RatchetError):
            s.next_send_key()
        s.destroy()  # idempotent
    finally:
        s.sock.close()
        other.close()


## ======================================================================= _install_session tie-break


def _mk_session(peer_fp, sock_pair=None):
    sa, sb = sock_pair or socket.socketpair()
    return network.Session(sa, peer_fp, _ratchet_pair()[0], os.urandom(32)), sb


@pytest.fixture
def two_nodes(tmp_path, fast_kdf):
    a, b = Peer(tmp_path, "alice", listen=False), Peer(tmp_path, "bob", listen=False)
    a.add_contact(
        b
    )  # _install_session refuses sessions of contacts that are no longer in storage (revoked)
    b.add_contact(a)
    yield a, b
    a.close()
    b.close()


def test_tie_break_exactly_one_side_prefers_inbound(two_nodes):
    """Both nodes must reach opposite conclusions: the smaller fingerprint keeps inbound, the greater keeps outbound."""
    a, b = two_nodes
    decisions = {}
    for me, other in (two_nodes, two_nodes[::-1]):
        old, old_peer = _mk_session(other.fp)
        new, new_peer = _mk_session(other.fp)
        assert me.net._install_session(other.fp, old, is_inbound=True) is False
        discarded_inbound = me.net._install_session(other.fp, new, is_inbound=True)
        kept_inbound = discarded_inbound is False
        decisions[me.fp] = kept_inbound
        for s_ in (old, new):
            s_.sock.close()
        old_peer.close()
        new_peer.close()
    assert decisions[a.fp] != decisions[b.fp]
    assert decisions[a.fp] == (a.fp < b.fp)


@pytest.mark.parametrize("old_inbound", [False, True])
def test_install_session_tie_break_keeps_the_preferred_connection(
    two_nodes, old_inbound
):
    for me, other in (two_nodes, two_nodes[::-1]):
        me_prefers_inbound = me.fp < other.fp
        old, old_peer = _mk_session(other.fp)
        new, new_peer = _mk_session(other.fp)
        assert me.net._install_session(other.fp, old, is_inbound=old_inbound) is False
        discarded = me.net._install_session(other.fp, new, is_inbound=not old_inbound)
        new_is_inbound = not old_inbound
        if new_is_inbound == me_prefers_inbound:  # new connection wins
            assert discarded is False and me.net.sessions[other.fp] is new
            assert not old.alive and old.ratchet._destroyed and new.alive
            closer = old_peer
        else:  # old connection stays
            assert discarded is True and me.net.sessions[other.fp] is old
            assert not new.alive and new.ratchet._destroyed and old.alive
            closer = new_peer
        # the loser is told with a CLOSE frame
        closer.settimeout(2)
        raw = closer.recv(5000)
        assert len(raw) == 4 + proto.MAX_FRAME_SIZE
        for s_ in (old, new):
            s_.sock.close()
        old_peer.close()
        new_peer.close()


@pytest.mark.parametrize(
    "peer_fp, node_prefers_inbound", [("f" * 64, True), ("0" * 64, False)]
)
def test_install_session_same_direction_twice_follows_the_node_preference(
    two_nodes, peer_fp, node_prefers_inbound
):
    """CHARACTERIZATION of current behaviour: the tie-break looks only at direction, not at age. A second INBOUND
    session replaces the first one only on the node that prefers inbound; the other node keeps the old session."""
    a, _ = two_nodes
    a.net.storage.add_contact(
        peer_fp,
        "peer",
        "127.0.0.1",
        12345,
        proto.b64(
            crypto.public_key_to_raw(crypto.generate_x25519_keypair().public_key())
        ),
    )
    assert (a.fp < peer_fp) == node_prefers_inbound
    s1, p1 = _mk_session(peer_fp)
    s2, p2 = _mk_session(peer_fp)
    a.net._install_session(peer_fp, s1, is_inbound=True)
    discarded = a.net._install_session(peer_fp, s2, is_inbound=True)
    if node_prefers_inbound:
        assert (
            discarded is False
            and a.net.sessions[peer_fp] is s2
            and not s1.alive
            and s2.alive
        )
    else:
        assert (
            discarded is True
            and a.net.sessions[peer_fp] is s1
            and s1.alive
            and not s2.alive
        )
    for x in (s1, s2):
        x.sock.close()
    p1.close()
    p2.close()


def test_install_session_replaces_a_dead_session_regardless_of_preference(two_nodes):
    a, b = two_nodes
    old, op = _mk_session(b.fp)
    a.net._install_session(b.fp, old, is_inbound=False)
    old.alive = False
    new, np_ = _mk_session(b.fp)
    for direction in (True, False):
        assert a.net._install_session(b.fp, new, is_inbound=direction) is False
        assert a.net.sessions[b.fp] is new
        a.net.sessions[b.fp] = old
        old.alive = False
    for x in (old, new):
        x.sock.close()
    op.close()
    np_.close()


def test_read_loop_reports_offline_when_replacement_session_is_dead(two_nodes):
    """A replacement object that exists but is not alive must not suppress the offline report."""
    a, b = two_nodes
    old, old_peer = _mk_session(b.fp)
    replacement, replacement_peer = _mk_session(b.fp)
    a.net.sessions[b.fp] = old
    t = threading.Thread(target=a.net._read_loop, args=(old, "127.0.0.1"), daemon=True)
    t.start()
    replacement.alive = False
    a.net.sessions[b.fp] = replacement
    old_peer.close()  # EOF: the old read loop exits and reports the peer offline
    t.join(5)
    assert not t.is_alive()
    assert (b.fp, "offline") in a.status
    old.sock.close()
    replacement.sock.close()
    replacement_peer.close()


def test_install_session_respects_the_global_session_cap(two_nodes):
    a, b = two_nodes
    a.net._session_cap = ratelimit.GlobalSessionCap(0)
    s, sp = _mk_session(b.fp)
    assert a.net._install_session(b.fp, s, is_inbound=True) is True
    assert b.fp not in a.net.sessions and not s.alive and s.ratchet._destroyed
    s.sock.close()
    sp.close()


## ======================================================================= handshake and key schedule


@pytest.fixture
def root_spy(monkeypatch):
    calls = []
    real = crypto.derive_root_key

    def spy(ikm, na, nb):
        r = real(ikm, na, nb)
        calls.append((ikm, na, nb, r))
        return r

    monkeypatch.setattr(crypto, "derive_root_key", spy)
    return calls, real


def test_both_sides_derive_the_same_root_from_ephemeral_secrets(peers, root_spy):
    a, b = peers
    calls, real = root_spy
    connect(a, b)
    assert wait_for(lambda: len(calls) == 2)
    (ikm1, na1, nb1, root1), (ikm2, na2, nb2, root2) = calls
    assert root1 == root2 and ikm1 == ikm2 and (na1, nb1) == (na2, nb2)
    assert len(ikm1) == 96  # dh_ee || term1 || term2

    # What the OLD design used: static-static DH + public nonces. Stealing a static key gives exactly this
    static_only = crypto.x25519_shared_secret(a.ident.private_key, b.ident.public_key)
    assert real(static_only, na1, nb1) != root1
    # ... and the static-static DH is not even part of the key material
    assert static_only not in ikm1


def test_each_session_gets_a_fresh_root(peers, root_spy):
    a, b = peers
    calls, _ = root_spy
    connect(a, b)
    assert wait_for(lambda: len(calls) == 2)
    first_root = calls[0][3]
    drop_session(a, b)
    assert wait_for(lambda: no_sessions(a, b))
    connect(a, b)
    assert wait_for(lambda: len(calls) == 4)
    assert calls[2][3] == calls[3][3] and calls[2][3] != first_root
    assert calls[2][0] != calls[0][0]  # ephemeral keys are never reused across sessions


def test_ratchets_are_seeded_consistently_by_the_handshake(peers):
    a, b = peers
    sa, sb = connect(a, b)
    ra, rb = sa.ratchet, sb.ratchet  # a opened the connection -> initiator
    assert (
        ra._cks is not None and ra._ckr is None
    )  # initiator can send at once, nothing to receive yet
    assert (
        rb._ckr is not None and rb._cks is None
    )  # responder can receive at once, sends after a DH step
    assert ra._dhr == rb._dhs_pub and rb._dhr == ra._dhs_pub
    assert bytes(ra._rk) == bytes(rb._rk)


def test_session_ratchet_is_destroyed_when_the_connection_ends(peers):
    a, b = peers
    sa, sb = connect(a, b)
    drop_session(a, b)
    assert wait_for(lambda: no_sessions(a, b))
    for s in (sa, sb):
        assert not s.alive and s.ratchet._destroyed
        assert all(
            x is None or x == bytearray(32)
            for x in (s.ratchet._rk, s.ratchet._cks, s.ratchet._ckr)
        )


## ======================================================================= message flows


def test_ping_pong_many_dh_steps_and_identical_histories(peers):
    a, b = peers
    expected = []
    for i in range(12):
        send_and_wait(a, b, f"a{i}")
        expected.append(f"a{i}")
        send_and_wait(b, a, f"b{i}")
        expected.append(f"b{i}")
    # the sender stores its own "out" row right AFTER sending, so it can lag the ACK by a scheduler tick
    assert wait_for(
        lambda: (
            len(a.storage.get_history(b.fp)) == 24
            and len(b.storage.get_history(a.fp)) == 24
        )
    )
    ha = [m["text"] for m in a.storage.get_history(b.fp)]
    hb = [m["text"] for m in b.storage.get_history(a.fp)]
    assert sorted(ha) == sorted(hb) == sorted(expected)
    assert not a.storage.has_pending(b.fp) and not b.storage.has_pending(a.fp)
    assert len({m["id"] for m in a.storage.get_history(b.fp)}) == 24


def test_wire_headers_progress_like_a_double_ratchet(peers, monkeypatch):
    a, b = peers
    seen = []
    real = proto.build_message

    def spy(msg_id, sender_fp, ts, nonce, ct, chain_index, dh_raw, pn):
        seen.append((sender_fp, dh_raw, pn, chain_index))
        return real(msg_id, sender_fp, ts, nonce, ct, chain_index, dh_raw, pn)

    monkeypatch.setattr(proto, "build_message", spy)
    for i in range(3):
        send_and_wait(a, b, f"a{i}")
    send_and_wait(b, a, "reply")
    send_and_wait(a, b, "after-reply")
    a_hdrs = [(dh, pn, n) for fp, dh, pn, n in seen if fp == a.fp]
    b_hdrs = [(dh, pn, n) for fp, dh, pn, n in seen if fp == b.fp]
    assert [n for _, _, n in a_hdrs] == [0, 1, 2, 0]
    assert len({dh for dh, _, _ in a_hdrs[:3]}) == 1  # same key within a burst
    assert (
        a_hdrs[3][0] != a_hdrs[0][0] and a_hdrs[3][1] == 3
    )  # rotated after the reply, pn = 3
    assert b_hdrs[0][0] not in {dh for dh, _, _ in a_hdrs}  # b has its own key
    assert b_hdrs[0][1] == 0


def test_responder_speaks_first_over_a_real_connection(peers):
    a, b = peers
    sa, sb = connect(a, b)  # a opened, b is the responder
    assert sb.ratchet._cks is None
    send_and_wait(b, a, "responder first")
    send_and_wait(a, b, "initiator answers")
    send_and_wait(b, a, "and again")
    assert (
        a.net.sessions[b.fp] is sa and b.net.sessions[a.fp] is sb
    )  # one connection throughout


def test_simultaneous_bidirectional_bursts_keep_both_ratchets_in_sync(peers):
    """Stress for the lock design: receive-side DH steps rewrite the SENDING chain while the other thread is sending"""
    a, b = peers
    connect(a, b)
    n = 30
    ts = [
        threading.Thread(
            target=lambda p=p, q=q, i=i: p.net.send_text(q.fp, f"{p.name}-{i}")
        )
        for i in range(n)
        for p, q in ((a, b), (b, a))
    ]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert wait_for(lambda: len(a.received) == n and len(b.received) == n, 30), (
        len(a.received),
        len(b.received),
    )
    assert sorted(b.texts()) == sorted(f"alice-{i}" for i in range(n))
    assert sorted(a.texts()) == sorted(f"bob-{i}" for i in range(n))
    assert wait_for(
        lambda: not a.storage.has_pending(b.fp) and not b.storage.has_pending(a.fp), 30
    )
    assert not any(
        "desync" in m or "cannot decipher" in m for _, m in a.statusbar + b.statusbar
    )


@pytest.mark.parametrize(
    "text",
    [
        "x" * proto.MAX_MESSAGE_BYTES,
        "🔐" * (proto.MAX_MESSAGE_BYTES // 4),
        "àèìòù ñ ç 漢字 " * 20,
        "a",
    ],
)
def test_boundary_payloads_roundtrip(peers, text):
    a, b = peers
    assert len(text.encode()) <= proto.MAX_MESSAGE_BYTES
    send_and_wait(a, b, text)
    assert b.received[-1][1] == text


def test_replayed_packet_is_acked_but_neither_delivered_nor_stored_twice(peers):
    a, b = peers
    sa, sb = connect(a, b)
    captured = []
    orig = sa.send
    sa.send = lambda p: (
        captured.append(p) if p.get("type") == "MESSAGE" else None,
        orig(p),
    )[1]
    send_and_wait(a, b, "once")
    nr_before = sb.ratchet._nr
    acks_before = len(a.acked)
    sa.send(captured[0])  # attacker/bug replays the exact same wire packet
    assert wait_for(
        lambda: len(a.acked) > acks_before
    )  # peer re-ACKs (lets a lost-ACK sender stop retrying)
    time.sleep(0.3)
    assert b.texts() == ["once"] and len(b.storage.get_history(a.fp)) == 1
    assert sb.ratchet._nr == nr_before  # and no ratchet step was wasted
    assert sb.alive


def test_sender_field_mismatch_is_ignored(peers):
    a, b = peers
    sa, sb = connect(a, b)
    _mk, h = sa.next_send_key()
    other_fp = "c" * 64
    pkt = proto.build_message(
        proto.new_message_id(),
        other_fp,
        proto.now_ms(),
        b"n" * 12,
        b"c" * 40,
        h.n,
        h.dh,
        h.pn,
    )
    sa.send(proto.add_padding(pkt))
    assert wait_for(lambda: any("Sender mismatch" in m for _, m in b.statusbar))
    assert b.received == [] and sb.alive


def test_tampered_ciphertext_is_dropped_without_desynchronising(peers):
    a, b = peers
    sa, sb = connect(a, b)
    mk, h = sa.next_send_key()  # consumes index 0 on the sender
    nonce, ct = crypto.encrypt_message(
        mk, "forged", b"wrong aad"
    )  # authenticates under the wrong AAD
    pkt = proto.build_message(
        proto.new_message_id(), a.fp, proto.now_ms(), nonce, ct, h.n, h.dh, h.pn
    )
    sa.send(proto.add_padding(pkt))
    assert wait_for(lambda: any("cannot decipher" in m for _, m in b.statusbar))
    assert b.received == [] and sb.alive and sb.ratchet._nr == 0  # nothing advanced
    send_and_wait(a, b, "genuine")  # index 1: index 0 is skipped, not fatal
    assert b.texts() == ["genuine"] and sb.alive


def test_gap_beyond_skip_limit_kills_session_and_the_message_is_redelivered_on_a_new_one(
    peers,
):
    a, b = peers
    sa, _sb = connect(a, b)
    for _ in range(ratchet_mod.MAX_CHAIN_SKIP + 20):
        sa.next_send_key()  # sender races far ahead (lost traffic)
    a.net.send_text(b.fp, "after the gap")
    assert wait_for(lambda: any("desync" in m for _, m in b.statusbar)), (
        "receiver did not flag the desync"
    )
    assert wait_for(lambda: no_sessions(a, b))  # session torn down on both ends
    assert b.received == []
    # next activity re-handshakes (fresh ratchet) and the still-pending message goes out
    a.net.send_text(b.fp, "trigger")
    assert wait_for(lambda: set(b.texts()) == {"after the gap", "trigger"}, 20), (
        b.texts()
    )
    assert a.net.sessions[b.fp] is not sa


def test_invalid_ratchet_key_length_closes_the_session(peers):
    a, b = peers
    sa, sb = connect(a, b)
    pkt = proto.build_message(
        proto.new_message_id(),
        a.fp,
        proto.now_ms(),
        b"n" * 12,
        b"c" * 40,
        0,
        b"short",
        0,
    )
    sa.send(proto.add_padding(pkt))
    assert wait_for(lambda: not sb.alive)
    assert wait_for(lambda: no_sessions(a, b))
    assert b.received == []


def test_peer_close_packet_ends_session_and_marks_offline(peers):
    a, b = peers
    sa, sb = connect(a, b)
    sa.send(proto.add_padding(proto.build_close(a.fp)))
    assert wait_for(lambda: not sb.alive)
    assert wait_for(lambda: (a.fp, "offline") in b.status)


def test_close_packet_with_wrong_sender_is_ignored(peers):
    a, b = peers
    sa, sb = connect(a, b)
    sa.send(proto.add_padding(proto.build_close("d" * 64)))
    time.sleep(0.4)
    assert sb.alive
    send_and_wait(a, b, "still connected")


def test_lost_message_is_recovered_by_retransmission_through_the_skipped_key(
    peers, fast_retransmit
):
    """Drop the first transmission of m1; m2 arrives first; the watchdog resends m1's SAME packet."""
    a, b = peers
    a.net.start_ack_watchdog()
    sa, sb = connect(a, b)
    m1 = proto.new_message_id()
    lose_first_transmission(sa, [m1])
    a.net.send_text(b.fp, "first", msg_id=m1)
    assert wait_for(lambda: m1 in a.net.pending_acks)
    a.net.send_text(b.fp, "second")
    assert wait_for(lambda: "second" in b.texts())
    assert "first" not in b.texts()  # genuinely out of order at this point
    assert wait_for(lambda: "first" in b.texts(), 10), "retransmission was not accepted"
    assert b.texts() == ["second", "first"]
    assert wait_for(lambda: not a.storage.has_pending(b.fp))
    assert (
        sa.alive and sb.alive and a.net.sessions[b.fp] is sa
    )  # the old design killed the session here
    assert sa.ratchet._ns == 2  # retransmit did NOT consume another ratchet step


def test_retransmitted_message_survives_a_dh_step_in_between(peers, fast_retransmit):
    a, b = peers
    a.net.start_ack_watchdog()
    sa, _sb = connect(a, b)
    m1 = proto.new_message_id()
    lose_first_transmission(sa, [m1])
    a.net.send_text(b.fp, "lost-1", msg_id=m1)
    assert wait_for(lambda: m1 in a.net.pending_acks)
    send_and_wait(a, b, "chain1-later")  # b sees index 1, skips 0
    send_and_wait(b, a, "reply")  # b's DH step
    send_and_wait(a, b, "chain2")  # a's DH step: pn = 2
    assert wait_for(
        lambda: "lost-1" in b.texts(), 10
    )  # old-chain message accepted after TWO DH steps


def test_unhandled_race_flush_on_a_destroyed_session_is_harmless(peers, monkeypatch):
    a, b = peers
    sa, _sb = connect(a, b)
    sa.alive = False
    sa.destroy()  # as the read loop does when the peer disconnects
    monkeypatch.setattr(
        a.net, "_get_or_connect", lambda contact: sa
    )  # flush still holds the dead session
    errors = []
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(args))
    a.storage.enqueue_outbox("m-race", b.fp, "stays queued")
    a.net._flush_outbox_for_locked(b.fp)  # must not raise
    assert not errors
    assert a.storage.get_pending_ids(b.fp) == {"m-race"}  # message not lost


def test_ack_that_arrives_before_pending_acks_registration_does_not_leave_an_orphan_entry(
    peers,
):
    a, b = peers
    sa, _sb = connect(a, b)
    mid = proto.new_message_id()
    original = sa.send

    def send_then_wait_for_the_ack(packet):
        original(packet)
        if packet.get("type") == "MESSAGE":  # emulate a preempted sender thread:
            assert wait_for(
                lambda: mid in a.acked
            )  # the ACK is fully processed before send() returns

    sa.send = send_then_wait_for_the_ack

    a.net.send_text(b.fp, "raced", msg_id=mid)
    assert wait_for(lambda: mid in a.acked)
    assert wait_for(lambda: len(a.storage.get_history(b.fp)) == 1)
    time.sleep(0.2)
    assert (
        mid not in a.net.pending_acks
    )  # delivered AND acked: nothing may still be pending


def test_incoming_message_is_neither_acked_nor_consumed_when_the_db_write_fails(
    peers, fast_retransmit, monkeypatch
):
    a, b = peers
    a.net.start_ack_watchdog()
    connect(a, b)
    real, calls = b.storage.store_message, {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(b.storage, "store_message", flaky)

    mid = a.net.send_text(b.fp, "survives a failed write")
    assert wait_for(lambda: mid in a.acked, 10), (
        "the retransmission must be decryptable and stored after the failure"
    )
    assert b.texts() == ["survives a failed write"]
    assert calls["n"] >= 2
    assert any("cannot store" in m for _, m in b.statusbar)


def test_outgoing_db_failure_sends_nothing_and_consumes_no_ratchet_step(
    peers, monkeypatch
):
    a, b = peers
    sa, _sb = connect(a, b)
    real, calls = a.storage.store_message, {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(a.storage, "store_message", flaky)

    a.net.send_text(b.fp, "retried")
    assert wait_for(lambda: calls["n"] >= 1)
    time.sleep(0.3)
    assert b.received == [] and sa.ratchet._ns == 0 and not a.net.pending_acks
    a.net._flush_outbox_for(b.fp)  # next flush: everything still intact
    assert wait_for(lambda: b.texts() == ["retried"])


## ======================================================================= reconnection


def test_message_queued_while_peer_is_down_is_delivered_when_it_comes_up(
    tmp_path, fast_kdf
):
    port = free_port()
    a = Peer(tmp_path, "alice")
    ghost = Peer(
        tmp_path, "bob", port=port, listen=False
    )  # identity exists, nothing listens yet
    a.add_contact(ghost)
    mid = a.net.send_text(ghost.fp, "are you there?")
    assert wait_for(lambda: a.storage.has_pending(ghost.fp)) and a.received == []
    time.sleep(0.5)
    assert ghost.received == [] and a.storage.has_pending(ghost.fp)
    try:
        ghost.add_contact(a)
        ghost.net.start_listener(port=port)  # peer comes online
        a.net.broadcast_presence(
            "online", wait=5
        )  # presence tick reconnects and flushes the outbox
        assert wait_for(lambda: ghost.texts() == ["are you there?"], 15)
        assert wait_for(lambda: mid in a.acked)
        assert not a.storage.has_pending(ghost.fp)
    finally:
        a.close()
        ghost.close()


def test_conversation_survives_a_dropped_connection_with_a_fresh_ratchet(peers):
    a, b = peers
    send_and_wait(a, b, "before")
    old_session = a.net.sessions[b.fp]
    old_rk = bytes(old_session.ratchet._rk)
    drop_session(b, a)
    assert wait_for(lambda: no_sessions(a, b))
    send_and_wait(b, a, "after drop, b -> a")
    send_and_wait(a, b, "after drop, a -> b")
    new_session = a.net.sessions[b.fp]
    assert new_session is not old_session and bytes(new_session.ratchet._rk) != old_rk
    assert b.texts() == ["before", "after drop, a -> b"] and a.texts() == [
        "after drop, b -> a"
    ]


@pytest.mark.parametrize("attempt", range(4))
def test_simultaneous_connect_converges_to_a_working_session(
    tmp_path, fast_kdf, fast_retransmit, attempt
):
    a, b = Peer(tmp_path, "alice"), Peer(tmp_path, "bob")
    a.add_contact(b)
    b.add_contact(a)
    a.net.start_ack_watchdog()
    b.net.start_ack_watchdog()
    try:
        barrier = threading.Barrier(2)

        def go(p, q):
            barrier.wait()
            try:
                p.net._get_or_connect(p.contact_of(q))
            except Exception:  # noqa: BLE001, S110 - tie-break race: one dial may fail
                pass

        ts = [
            threading.Thread(target=go, args=(a, b)),
            threading.Thread(target=go, args=(b, a)),
        ]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        time.sleep(0.5)
        a.net.send_text(b.fp, "a says hi")
        b.net.send_text(a.fp, "b says hi")
        assert wait_for(
            lambda: "a says hi" in b.texts() and "b says hi" in a.texts(), 20
        ), (a.statusbar, b.statusbar)
        assert wait_for(
            lambda: not a.storage.has_pending(b.fp) and not b.storage.has_pending(a.fp),
            20,
        )
    finally:
        a.close()
        b.close()


def test_drop_contact_ends_the_reader_thread_smoke(peers):
    a, b = peers
    connect(a, b)
    a.net.drop_contact(b.fp)
    assert wait_for(lambda: (b.fp, "offline") in a.status, 5), (
        "reader thread still blocked in recv()"
    )


## ======================================================================= resource limits


def test_listener_connection_flood_guard_drops_excess_connections(peers):
    _a, b = peers
    socks = []
    try:
        for _ in range(network.CONN_MAX_PER_IP + 3):
            s = socket.create_connection(("127.0.0.1", b.port), timeout=2)
            socks.append(s)
            time.sleep(0.02)
        time.sleep(0.5)
        closed = 0
        for s in socks:
            s.settimeout(0.3)
            try:
                if s.recv(1) == b"":
                    closed += 1
            except TimeoutError:
                pass  # still in handshake: accepted
            except OSError:
                closed += 1
        assert closed >= 3  # everything past the per-IP budget was cut
    finally:
        for s in socks:
            s.close()


def test_global_session_cap_refuses_inbound_before_handshake(peers):
    a, b = peers
    b.net._session_cap = ratelimit.GlobalSessionCap(0)
    s = socket.create_connection(("127.0.0.1", b.port), timeout=2)
    try:
        s.settimeout(2)
        assert s.recv(1) == b""  # closed immediately, no handshake bytes consumed
    finally:
        s.close()
    a.net.send_text(b.fp, "should not arrive")
    time.sleep(1.0)
    assert b.received == []


def test_session_byte_rate_limit_drops_excess_frames_then_recovers(
    tmp_path, fast_kdf, monkeypatch
):
    frame_body = proto.MAX_FRAME_SIZE
    monkeypatch.setattr(network, "SESSION_MAX_BYTES_PER_WINDOW", 3 * frame_body)
    monkeypatch.setattr(network, "SESSION_WINDOW_SECONDS", 3)
    skew = [
        0.0
    ]  # fake clock offset for the limiters: sliding the window costs no real waiting
    monkeypatch.setattr(
        ratelimit,
        "time",
        types.SimpleNamespace(monotonic=lambda: time.monotonic() + skew[0]),
    )
    a, b = Peer(tmp_path, "alice"), Peer(tmp_path, "bob")
    a.add_contact(b)
    b.add_contact(a)
    try:
        sa, sb = connect(a, b)
        for _ in range(6):  # six frames inside one window; only three fit
            sa.send(
                proto.add_padding(proto.build_presence("PRESENCE", a.fp, "offline"))
            )
        time.sleep(0.8)
        assert [s for fp, s in b.status if fp == a.fp].count("offline") == 3
        skew[0] += 3.3  # window slides: traffic is accepted again
        sa.send(proto.add_padding(proto.build_presence("PRESENCE", a.fp, "offline")))
        assert wait_for(
            lambda: [s for fp, s in b.status if fp == a.fp].count("offline") == 4
        )
        assert sb.alive
    finally:
        a.close()
        b.close()


def test_handshakes_in_progress_count_towards_the_global_session_cap(peers):
    _a, b = peers
    b.net._session_cap = ratelimit.GlobalSessionCap(1)
    c1 = socket.create_connection(("127.0.0.1", b.port))
    try:
        assert wait_for(lambda: b.net._pending_handshakes == 1, 3)
        c2 = socket.create_connection(("127.0.0.1", b.port))
        c2.settimeout(3)
        try:
            assert c2.recv(1) == b""  # refused pre-handshake: c1 is still handshaking
        finally:
            c2.close()
    finally:
        c1.close()
    assert wait_for(lambda: b.net._pending_handshakes == 0, 5), (
        "the slot must be released when the handshake ends"
    )


## ======================================================================= presence fan-out (parallel, fire-and-forget)


def _silent_server():
    """Accepts TCP and never answers: a handshake against it blocks until WIRE_KEY_EXCHANGE_TIMEOUT"""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(10)
    accepted, conns = [], []

    def loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            accepted.append(1)
            conns.append(c)

    threading.Thread(target=loop, daemon=True).start()
    return srv, srv.getsockname()[1], accepted


def _add_silent_contact(peer, port):
    ghost = idmod.Identity(crypto.generate_x25519_keypair(), bytes(range(32)))
    peer.storage.add_contact(
        ghost.fingerprint, "silent", "127.0.0.1", port, proto.b64(ghost.public_key_raw)
    )
    return ghost


def test_presence_is_nonblocking_parallel_and_does_not_pile_up(peers):
    a, b = peers
    srv, sport, accepted = _silent_server()
    ghost = _add_silent_contact(a, sport)
    try:
        t0 = time.monotonic()
        a.net.broadcast_presence("online")
        a.net.broadcast_presence(
            "online"
        )  # second call while the silent peer is still "in flight"
        assert (
            time.monotonic() - t0 < 0.5
        )  # sequential code would block >= WIRE_KEY_EXCHANGE_TIMEOUT
        assert wait_for(
            lambda: (a.fp, "online") in b.status, 5
        )  # healthy peer not held back by the silent one
        assert len(accepted) == 1  # no second attempt against the silent peer
        assert ghost.fingerprint in a.net._presence_inflight
    finally:
        srv.close()


def test_offline_broadcast_uses_live_sessions_only_and_is_bounded(peers):
    a, b = peers
    srv, sport, accepted = _silent_server()
    _add_silent_contact(a, sport)
    connect(a, b)
    try:
        t0 = time.monotonic()
        a.net.broadcast_presence("offline", wait=1.0)
        assert time.monotonic() - t0 < 1.5
        assert wait_for(lambda: (a.fp, "offline") in b.status, 5)
        assert accepted == []  # never dialled the silent contact
    finally:
        srv.close()


def test_offline_broadcast_to_unreachable_contacts_returns_immediately(peers):
    a, _b = peers
    srv, sport, accepted = _silent_server()
    _add_silent_contact(a, sport)
    try:
        t0 = time.monotonic()
        a.net.broadcast_presence("offline", wait=5.0)  # no live sessions at all
        assert time.monotonic() - t0 < 0.5 and accepted == []
    finally:
        srv.close()


def test_no_online_announcement_after_shutdown_has_started(peers):
    a, b = peers
    a.net.broadcast_presence("offline", wait=0.5)  # raises the closing flag
    a.net.broadcast_presence("online", wait=1.0)
    time.sleep(0.4)
    assert (a.fp, "online") not in b.status


def test_presence_to_unreachable_contact_marks_it_offline(peers):
    a, b = peers
    a.storage.delete_contact(b.fp)
    port = free_port()  # nothing listens here
    ghost = idmod.Identity(crypto.generate_x25519_keypair(), bytes(range(32)))
    a.storage.add_contact(
        ghost.fingerprint, "gone", "127.0.0.1", port, proto.b64(ghost.public_key_raw)
    )
    a.net.broadcast_presence("online", wait=3)
    assert wait_for(lambda: (ghost.fingerprint, "offline") in a.status, 3)


def test_presence_roundtrip_sets_peer_online_on_both_sides(peers):
    a, b = peers
    a.net.broadcast_presence("online", wait=3)
    assert wait_for(
        lambda: (a.fp, "online") in b.status and (b.fp, "online") in a.status, 5
    )
    assert a.fp in b.net.peer_presence


## Thread robustness / outbox safety net


def test_ui_callback_exception_keeps_session_alive_and_still_acks(peers):
    """A UI callback that raises (e.g. closed screen) must not kill the reader thread nor skip the ACK."""
    a, b = peers
    sa, sb = connect(a, b)

    def boom(*args):
        raise RuntimeError("UI is gone")

    b.net.on_message = boom
    a.net.on_ack = boom
    mid = a.net.send_text(b.fp, "hello")
    assert wait_for(lambda: b.storage.message_exists(mid)), "message not stored"
    assert wait_for(lambda: not a.storage.has_pending(b.fp)), (
        "ACK was skipped because the UI callback raised"
    )
    assert sa.alive and sb.alive
    assert b.net.sessions[a.fp] is sb and a.net.sessions[b.fp] is sa


def test_unexpected_error_in_packet_handling_runs_session_cleanup(peers, monkeypatch):
    """Any unexpected exception while handling a packet must end the loop through the normal cleanup (no zombie session)."""
    a, b = peers
    _sa, sb = connect(a, b)

    def broken(session, packet, peer_ip):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(b.net, "_dispatch_packet", broken)
    a.net.send_text(b.fp, "trigger")
    assert wait_for(lambda: a.fp not in b.net.sessions), (
        "zombie session left in sessions"
    )
    assert not sb.alive
    assert sb.ratchet._destroyed  # key material released by the cleanup
    assert (a.fp, "offline") in b.status
    assert a.storage.has_pending(
        b.fp
    )  # not acked: the message stays queued, nothing is lost


def test_ack_watchdog_survives_an_exception_and_keeps_retransmitting(
    peers, fast_retransmit
):
    a, b = peers
    sa, _sb = connect(a, b)
    original = a.net._ack_watchdog_tick
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) <= 2:
            raise RuntimeError("watchdog hiccup")
        return original()

    a.net._ack_watchdog_tick = flaky
    a.net.start_ack_watchdog()
    m1 = proto.new_message_id()
    lose_first_transmission(sa, [m1])
    a.net.send_text(b.fp, "needs-retransmit", msg_id=m1)
    assert wait_for(lambda: "needs-retransmit" in b.texts(), 10), (
        "watchdog died after the exception"
    )
    assert len(calls) > 2
    assert wait_for(lambda: not a.storage.has_pending(b.fp))


def test_watchdog_does_not_remove_a_newer_pending_entry_for_the_same_message():
    """A stale watchdog snapshot for session A must not pop the entry re-registered by session B for the same message."""
    net = network.NetworkManager(
        identity=None, storage=None, on_statusbar_message=lambda *a: None
    )
    mid = proto.new_message_id()
    contact_id = "b" * 64

    class NewSession:
        alive = True

        def current_rto(self):
            return 5.0

        def send(self, packet):
            pass

    new_entry = {
        "contact_id": contact_id,
        "packet": {},
        "sent_at": 1.0,
        "session": NewSession(),
        "retries": 0,
    }

    class OldSession:
        def current_rto(self):
            return 0.0

        @property
        def alive(self):
            # Simulate a concurrent flush installing a new pending entry for the
            # same message ID after the watchdog took its snapshot.
            net.pending_acks[mid] = new_entry
            return False

        def send(self, packet):
            pass

    with net.pending_acks_lock:
        net.pending_acks[mid] = {
            "contact_id": contact_id,
            "packet": {},
            "sent_at": 0.0,
            "session": OldSession(),
            "retries": 0,
        }

    net._ack_watchdog_tick()

    assert net.pending_acks.get(mid) is new_entry, (
        "the watchdog removed a newer pending_acks entry for the same message"
    )


def test_outbox_is_retried_periodically_on_a_live_session(
    peers, fast_retransmit, monkeypatch
):
    """A message left in the outbox without any flush (lock timeout / enqueue race) is delivered by the safety net."""
    monkeypatch.setattr(network, "OUTBOX_RETRY_INTERVAL", 0.3)
    a, b = peers
    connect(a, b)
    mid = proto.new_message_id()
    a.storage.enqueue_outbox(
        mid, b.fp, "stuck"
    )  # no send_text(): nobody triggers a flush
    time.sleep(0.5)
    assert "stuck" not in b.texts()  # watchdog not started yet: nothing happens
    a.net.start_ack_watchdog()
    assert wait_for(lambda: "stuck" in b.texts(), 10), "outbox never retried"
    assert wait_for(lambda: mid in a.acked)
    assert b.texts().count("stuck") == 1  # no duplicate


def test_outbox_retry_skips_contacts_without_live_session(peers, monkeypatch):
    a, b = peers
    flushed = []
    monkeypatch.setattr(a.net, "_flush_if_online", flushed.append)
    a.storage.enqueue_outbox(proto.new_message_id(), b.fp, "offline-peer")
    a.net._retry_outbox_for_live_sessions()
    assert flushed == []  # periodic retry never dials by itself
    connect(a, b)
    flushed.clear()  # the handshake itself also flushes
    a.net._retry_outbox_for_live_sessions()
    assert flushed == [b.fp]


def test_flush_lock_timeout_is_logged_and_keeps_the_message_queued(peers, monkeypatch):
    a, b = peers
    # lock wait = _connect_budget(False) = CONNECT_TIMEOUT + WIRE_KEY_EXCHANGE_TIMEOUT + 2*HANDSHAKE_TIMEOUT + 10 = 0.1 s
    monkeypatch.setattr(network, "CONNECT_TIMEOUT", -9.9)
    monkeypatch.setattr(network, "WIRE_KEY_EXCHANGE_TIMEOUT", 0)
    monkeypatch.setattr(network, "HANDSHAKE_TIMEOUT", 0)
    warnings = []
    monkeypatch.setattr(
        network.logger, "warning", lambda msg, *args, **kw: warnings.append(msg)
    )
    a.storage.enqueue_outbox(proto.new_message_id(), b.fp, "waiting")
    lock = a.net._get_flush_lock(b.fp)
    with lock:
        a.net._flush_outbox_for(b.fp)
    assert any("Flush lock timeout" in w for w in warnings)
    assert any("retried automatically" in m for _, m in a.statusbar)
    assert a.storage.has_pending(b.fp)


## ---------------------------------------------------------------- clear chat (Ctrl+L) also discards the outbox


def test_clear_chat_discards_unacked_messages_and_stops_their_retransmission(
    peers, fast_retransmit
):
    a, b = peers
    a.net.start_ack_watchdog()
    sa, sb = connect(a, b)
    m1 = proto.new_message_id()
    lose_first_transmission(sa, [m1])  # sent on the wire but lost: no ACK will come
    a.net.send_text(b.fp, "lost-then-cleared", msg_id=m1)
    assert wait_for(lambda: m1 in a.net.pending_acks)
    a.net.clear_chat(b.fp)
    assert not a.storage.has_pending(b.fp) and a.storage.get_history(b.fp) == []
    assert not any(e["contact_id"] == b.fp for e in a.net.pending_acks.values())
    time.sleep(1.5)  # several RTO periods: a retransmission would show up here
    assert "lost-then-cleared" not in b.texts()
    assert not a.storage.has_pending(b.fp)
    assert sa.alive and sb.alive
    send_and_wait(
        a, b, "chat works after clear"
    )  # a gap in b's chain is tolerated through the skipped keys
    send_and_wait(b, a, "and in the other direction")


def test_clear_chat_discards_messages_queued_for_an_unreachable_peer(peers):
    a, b = peers
    a.storage.delete_contact(b.fp)
    port = free_port()  # nothing listens here
    a.storage.add_contact(
        b.fp, b.name, "127.0.0.1", port, proto.b64(b.ident.public_key_raw)
    )
    a.net.send_text(b.fp, "queued-1")
    a.net.send_text(b.fp, "queued-2")
    assert wait_for(lambda: len(a.storage.pending_for(b.fp)) == 2)
    a.net.clear_chat(b.fp)
    assert not a.storage.has_pending(b.fp)
    a.storage.delete_contact(b.fp)  # peer becomes reachable again
    a.add_contact(b)
    connect(a, b)
    send_and_wait(a, b, "fresh")
    assert b.texts() == ["fresh"]  # the cleared messages never arrive


def test_flush_skips_a_message_cleared_after_the_outbox_was_listed(peers, monkeypatch):
    """Race: the flush already holds its snapshot of the outbox when the chat is cleared."""
    a, b = peers
    connect(a, b)
    mid = proto.new_message_id()
    a.storage.enqueue_outbox(mid, b.fp, "cleared-in-the-race")
    original = a.storage.pending_for

    def snapshot_then_clear(contact_id):
        snapshot = original(contact_id)
        a.net.clear_chat(contact_id)  # the user presses Ctrl+L right now
        return snapshot

    monkeypatch.setattr(a.storage, "pending_for", snapshot_then_clear)
    a.net._flush_outbox_for(b.fp)
    time.sleep(0.5)
    assert "cleared-in-the-race" not in b.texts()
    assert a.storage.get_history(b.fp) == []  # not re-inserted into the history either
    assert mid not in a.net.pending_acks and not a.storage.has_pending(b.fp)


def test_clear_chat_only_affects_the_given_contact(peers):
    a, b = peers
    other = "9" * 64
    a.storage.add_contact(
        other, "Other", "127.0.0.1", free_port(), proto.b64(b.ident.public_key_raw)
    )
    a.storage.enqueue_outbox("keep-me", other, "other contact queue")
    a.storage.enqueue_outbox("drop-me", b.fp, "this chat")
    a.net.clear_chat(b.fp)
    assert a.storage.outbox_has("keep-me") and not a.storage.outbox_has("drop-me")


## ---------------------------------------------------------------- race / lifecycle regressions


def test_recv_exact_tolerates_concurrent_socket_close_oserror():
    class ClosedDuringRecv:
        def settimeout(self, value):
            if value is None:
                raise OSError(9, "Bad file descriptor")

        def recv(self, n):
            return b"abcd"

    assert proto.recv_exact(ClosedDuringRecv(), 4, timeout=1) == b"abcd"


def test_concurrent_outbound_connects_are_serialized_per_contact(peers, monkeypatch):
    a, b = peers
    cond = threading.Condition()
    state = {
        "dial_count": 0,
        "active": 0,
        "max_active": 0,
        "waiting": False,
        "acquirers": 0,
    }

    class TrackedLock:
        def __init__(self):
            self._lock = threading.Lock()

        def acquire(self, timeout=None):
            with cond:
                state["acquirers"] += 1
                if self._lock.locked() or state["acquirers"] >= 2:
                    state["waiting"] = True
                    cond.notify_all()
            if timeout is None:
                return self._lock.acquire()
            return self._lock.acquire(timeout=timeout)

        def release(self):
            self._lock.release()

    tracked = TrackedLock()
    real_get_connect_lock = a.net._get_connect_lock

    def tracked_get_connect_lock(contact_id):
        return tracked if contact_id == b.fp else real_get_connect_lock(contact_id)

    monkeypatch.setattr(a.net, "_get_connect_lock", tracked_get_connect_lock)

    real_connect_ip = a.net._connect_ip

    def coordinated_connect_ip(cid, ip, port):
        with cond:
            state["dial_count"] += 1
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
            cond.notify_all()
            # Wait until the other thread either also dials (bug: no serialization) or is blocked on the connect lock
            while state["dial_count"] < 2 and not state["waiting"]:
                cond.wait(timeout=5)
        try:
            return real_connect_ip(cid, ip, port)
        finally:
            with cond:
                state["active"] -= 1

    monkeypatch.setattr(a.net, "_connect_ip", coordinated_connect_ip)

    results, errors = [], []
    start = threading.Barrier(2)
    contact = a.contact_of(b)

    def go():
        start.wait()
        try:
            results.append(a.net._get_or_connect(contact))
        except Exception as e:  # noqa: BLE001 - capture any worker failure for the assertion
            errors.append(e)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert all(not t.is_alive() for t in threads)
    assert errors == []
    assert state["dial_count"] == 1 and state["max_active"] == 1
    assert len(results) == 2 and results[0] is results[1] and results[0].alive
    assert a.net.sessions[b.fp] is results[0]
    send_and_wait(a, b, "after serialized connect")


def test_superseded_session_cleanup_does_not_report_offline(two_nodes):
    a, b = two_nodes
    old, old_peer = _mk_session(b.fp)
    new, new_peer = _mk_session(b.fp)
    statuses = []
    a.net.on_status = lambda fp, st: statuses.append((fp, st))

    with a.net.sessions_lock:
        a.net.sessions[b.fp] = old
    t = threading.Thread(target=a.net._read_loop, args=(old, None), daemon=True)
    t.start()
    # Replace with a new alive session while old reader is blocked in recv()
    with a.net.sessions_lock:
        a.net.sessions[b.fp] = new
    old.alive = False
    try:
        old.sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    t.join(5)
    try:
        assert not t.is_alive()
        assert (b.fp, "offline") not in statuses
        assert a.net.sessions[b.fp] is new and new.alive
        assert not old.alive and old.ratchet._destroyed
    finally:
        for s in (old.sock, old_peer, new.sock, new_peer):
            try:
                s.close()
            except OSError:
                pass


def test_stale_flush_after_clear_chat_does_not_dial(peers, monkeypatch):
    a, b = peers
    a.storage.delete_contact(b.fp)
    a.storage.add_contact(
        b.fp, b.name, "127.0.0.1", free_port(), proto.b64(b.ident.public_key_raw)
    )
    monkeypatch.setattr(
        a.net, "_flush_outbox_for", lambda contact_id: None
    )  # spawned flush must not race the test
    a.net.send_text(b.fp, "queued")
    a.net.clear_chat(b.fp)
    dialed = []
    monkeypatch.setattr(
        a.net, "_get_or_connect", lambda contact: dialed.append(contact)
    )
    a.net._flush_outbox_for_locked(b.fp)
    assert dialed == []
    assert not a.storage.has_pending(b.fp)


## ---------------------------------------------------------------- clear_chat vs watchdog / flush windows


def test_ack_watchdog_does_not_retransmit_a_message_cleared_after_the_snapshot(peers):
    a, b = peers
    reached = threading.Event()
    barrier = threading.Barrier(2)

    class BlockingSession:
        def __init__(self):
            self.sent = []
            self._waited = False

        @property
        def alive(self):
            if not self._waited:
                self._waited = True
                reached.set()
                barrier.wait(5)
            return True

        def current_rto(self):
            return 0.0

        def send(self, packet):
            self.sent.append(packet)

    session = BlockingSession()
    mid = proto.new_message_id()
    with a.net.pending_acks_lock:
        a.net.pending_acks[mid] = {
            "contact_id": b.fp,
            "packet": proto.add_padding(proto.build_close(a.fp)),
            "sent_at": 0.0,
            "session": session,
            "retries": 0,
        }

    t = threading.Thread(target=a.net._ack_watchdog_tick)
    t.start()
    assert reached.wait(5)
    a.net.clear_chat(b.fp)
    barrier.wait(5)
    t.join(5)
    assert not t.is_alive()
    assert session.sent == []
    assert mid not in a.net.pending_acks


def test_flush_skips_a_message_cleared_after_the_outbox_lock_is_released(peers):
    a, b = peers
    sa, _sb = connect(a, b)
    mid = proto.new_message_id()
    a.storage.enqueue_outbox(mid, b.fp, "cleared-after-lock")
    entered, release = threading.Event(), threading.Event()
    real_lock = a.net._outbox_state_lock
    main_thread = threading.current_thread()

    class GuardedLock:
        def __init__(self, inner):
            self._inner = inner
            self._fired = False

        def __enter__(self):
            return self._inner.__enter__()

        def __exit__(self, *exc):
            self._inner.__exit__(*exc)
            if not self._fired and threading.current_thread() is not main_thread:
                self._fired = True
                entered.set()
                assert release.wait(5)
            return False

    a.net._outbox_state_lock = GuardedLock(real_lock)
    sent_packets = []
    original_send = sa.send

    def spy_send(packet):
        sent_packets.append(packet)
        return original_send(packet)

    sa.send = spy_send
    t = threading.Thread(target=a.net._flush_outbox_for_locked, args=(b.fp,))
    t.start()
    assert entered.wait(5)
    a.net.clear_chat(b.fp)
    release.set()
    t.join(5)
    assert not t.is_alive()
    assert not any(packet.get("id") == mid for packet in sent_packets)
    assert mid not in a.net.pending_acks
    assert not a.storage.has_pending(b.fp)
    assert a.storage.get_history(b.fp) == []


def test_flush_does_not_resurrect_history_for_a_revoked_contact(peers, monkeypatch):
    a, b = peers
    connect(a, b)
    mid = proto.new_message_id()
    a.storage.enqueue_outbox(mid, b.fp, "revoked-in-flight")
    real_outbox_has = a.storage.outbox_has
    reached, release = threading.Event(), threading.Event()

    def outbox_has_spy(msg_id):
        result = real_outbox_has(msg_id)
        if msg_id == mid:
            reached.set()
            assert release.wait(5)
        return result

    monkeypatch.setattr(a.storage, "outbox_has", outbox_has_spy)
    t = threading.Thread(target=a.net._flush_outbox_for_locked, args=(b.fp,))
    t.start()
    assert reached.wait(5)
    a.storage.delete_contact(b.fp)
    release.set()
    t.join(5)
    assert not t.is_alive()
    assert a.storage.get_history(b.fp) == []
    assert not a.storage.message_exists(mid)


## ---------------------------------------------------------------- callback robustness / ACK scoping


@pytest.mark.parametrize("exc_type", [proto.InvalidPacket, RuntimeError])
def test_inbound_handshake_failure_closes_socket_even_if_callback_raises(
    peers, monkeypatch, exc_type
):
    _a, b = peers
    s_server, s_client = socket.socketpair()
    try:

        def boom(*args):
            raise RuntimeError("UI is gone")

        def fail(*args, **kwargs):
            raise exc_type("boom")

        b.net.on_statusbar_message = boom
        monkeypatch.setattr(b.net, "_do_handshake_inbound", fail)
        assert b.net._accept_inbound(s_server, ("127.0.0.1", 12345), False) is None
        assert s_server.fileno() == -1
        assert b.net.sessions == {}
    finally:
        for s in (s_server, s_client):
            try:
                s.close()
            except OSError:
                pass


def test_inbound_online_callback_raising_does_not_leave_a_zombie_session(
    peers, monkeypatch
):
    a, b = peers
    s_server, s_client = socket.socketpair()
    session = network.Session(
        s_server, a.fp, _ratchet_pair()[0], os.urandom(32), contact_id=a.fp
    )
    b.net.sessions[a.fp] = session
    read_started = []
    monkeypatch.setattr(
        b.net, "_accept_inbound", lambda sock, addr, onion=False: session
    )
    monkeypatch.setattr(b.net, "_read_loop", lambda sess, ip: read_started.append(sess))

    def boom(*args):
        raise RuntimeError("UI is gone")

    b.net.on_status = boom
    try:
        b.net._handle_inbound(s_client, ("127.0.0.1", 12345))
        assert read_started == [session]
        assert b.net.sessions.get(a.fp) is session
    finally:
        session.sock.close()
        s_client.close()


def test_flush_completes_and_releases_lock_when_statusbar_callback_raises(
    peers, monkeypatch
):
    a, b = peers
    mid = proto.new_message_id()
    a.storage.enqueue_outbox(mid, b.fp, "queued")
    a.net.on_statusbar_message = lambda *args: (_ for _ in ()).throw(
        RuntimeError("UI is gone")
    )
    monkeypatch.setattr(
        a.net,
        "_get_or_connect",
        lambda contact: (_ for _ in ()).throw(RuntimeError("dial failed")),
    )
    errors = []

    def run_flush():
        try:
            a.net._flush_outbox_for(b.fp)
        except Exception as e:  # noqa: BLE001 - capture any worker failure for the assertion
            errors.append(e)

    t = threading.Thread(target=run_flush)
    t.start()
    t.join(5)
    assert not t.is_alive()
    assert errors == []
    assert mid not in a.net.pending_acks
    assert a.storage.has_pending(b.fp)
    assert not a.net._get_flush_lock(b.fp).locked()


def test_message_ack_for_another_contacts_message_is_ignored(peers):
    a, b = peers
    sa, sb = connect(a, b)
    other_fp = "c" * 64
    a.storage.add_contact(
        other_fp, "other", "127.0.0.1", free_port(), proto.b64(b.ident.public_key_raw)
    )
    other_mid = proto.new_message_id()
    outbox_only_mid = proto.new_message_id()
    a.storage.enqueue_outbox(other_mid, other_fp, "belongs to the other contact")
    a.storage.enqueue_outbox(outbox_only_mid, other_fp, "outbox only")
    with a.net.pending_acks_lock:
        a.net.pending_acks[other_mid] = {
            "contact_id": other_fp,
            "packet": proto.add_padding(proto.build_close(a.fp)),
            "sent_at": time.time(),
            "session": sa,
            "retries": 0,
        }

    # Authenticated peer b ACKs message ids that belong to another contact's outbox
    sb.send(proto.add_padding(proto.build_message_ack(other_mid, b.fp)))
    sb.send(proto.add_padding(proto.build_message_ack(outbox_only_mid, b.fp)))
    sb.send(proto.add_padding(proto.build_presence("PRESENCE", b.fp, "online")))
    assert wait_for(lambda: b.fp in a.net.peer_presence, 5)
    assert other_mid in a.net.pending_acks
    assert a.storage.outbox_has(other_mid) and a.storage.outbox_has(outbox_only_mid)
    assert other_mid not in a.acked


## ---------------------------------------------------------------- lock wait budgets (FIX 6)


def test_connect_budget_covers_full_worst_case_handshake(monkeypatch):
    monkeypatch.setattr(network, "CONNECT_TIMEOUT", 1)
    monkeypatch.setattr(network, "WIRE_KEY_EXCHANGE_TIMEOUT", 2)
    monkeypatch.setattr(network, "HANDSHAKE_TIMEOUT", 3)
    monkeypatch.setattr(network, "ONION_CONNECT_TIMEOUT", 4)
    monkeypatch.setattr(network, "ONION_HANDSHAKE_TIMEOUT", 5)
    assert network._connect_budget(False) == 1 + 2 + 2 * 3 + 10
    assert network._connect_budget(True) == 4 + 5 + 2 * 5 + 10


def test_get_or_connect_waits_full_handshake_budget_on_connect_lock(peers, monkeypatch):
    a, b = peers
    monkeypatch.setattr(network, "CONNECT_TIMEOUT", 1)
    monkeypatch.setattr(network, "WIRE_KEY_EXCHANGE_TIMEOUT", 2)
    monkeypatch.setattr(network, "HANDSHAKE_TIMEOUT", 3)
    timeouts = []

    class RecordingLock:
        def acquire(self, timeout=None):
            timeouts.append(timeout)
            return False

        def release(self):
            pass

    monkeypatch.setattr(a.net, "_get_connect_lock", lambda contact_id: RecordingLock())
    with pytest.raises(RuntimeError, match="Timed out connecting"):
        a.net._get_or_connect(a.contact_of(b))
    assert timeouts == [1 + 2 + 2 * 3 + 10]


def test_flush_lock_uses_full_handshake_budget(peers, monkeypatch):
    a, b = peers
    monkeypatch.setattr(network, "CONNECT_TIMEOUT", 1)
    monkeypatch.setattr(network, "WIRE_KEY_EXCHANGE_TIMEOUT", 2)
    monkeypatch.setattr(network, "HANDSHAKE_TIMEOUT", 3)
    timeouts = []

    class RecordingLock:
        def acquire(self, timeout=None):
            timeouts.append(timeout)
            return False

        def release(self):
            pass

    monkeypatch.setattr(a.net, "_get_flush_lock", lambda contact_id: RecordingLock())
    a.net._flush_outbox_for(b.fp)
    assert timeouts == [1 + 2 + 2 * 3 + 10]


## ---------------------------------------------------------------- shared-IP candidate loop (FIX 5)


def test_handshake_succeeds_with_one_corrupt_candidate_key_sharing_the_ip(
    tmp_path, fast_kdf
):
    a, b = Peer(tmp_path, "alice"), Peer(tmp_path, "bob")
    try:
        a.add_contact(b)
        b.add_contact(a)
        # Another contact with the same IP whose stored key is a low-order X25519 point:
        # x25519_shared_secret raises for it; the valid candidate must still complete the handshake.
        b.storage.add_contact(
            "c" * 64, "bad", "127.0.0.1", free_port(), proto.b64(bytes(32))
        )
        sa, sb = connect(a, b)
        assert sa.alive and sb.alive
        send_and_wait(a, b, "still works")
    finally:
        a.close()
        b.close()


def test_establish_wire_key_candidates_all_invalid_raises_peer_mismatch(peers):
    a, _b = peers
    s_server, s_client = socket.socketpair()
    try:
        eph_pub = crypto.public_key_to_raw(
            crypto.generate_x25519_keypair().public_key()
        )
        s_client.sendall(eph_pub)
        with pytest.raises(network.PeerMismatch):
            a.net._establish_wire_key_candidates(s_server, [bytes(32)])
    finally:
        for s in (s_server, s_client):
            try:
                s.close()
            except OSError:
                pass


def test_inbound_handshake_from_unknown_ip_is_clean_peer_mismatch(peers, monkeypatch):
    _a, b = peers
    s_server, s_client = socket.socketpair()
    logged = []
    monkeypatch.setattr(
        network.logger, "exception", lambda *args, **kwargs: logged.append(args)
    )
    try:
        assert b.net._accept_inbound(s_server, ("203.0.113.55", 12345), False) is None
        assert b.net.sessions == {}
        assert s_server.fileno() == -1
        assert any(
            "Failed handshake" in m and "203.0.113.55" in m for _, m in b.statusbar
        )
        assert logged == []
    finally:
        for s in (s_server, s_client):
            try:
                s.close()
            except OSError:
                pass


## ---------------------------------------------------------------- stop / stop_onion race guards (FIX 7)


def test_presence_loop_stops_during_sleep_without_broadcasting_after_stop(
    peers, monkeypatch
):
    a, _b = peers
    monkeypatch.setattr(network, "PRESENCE_INTERVAL", 60)
    calls = []
    monkeypatch.setattr(
        a.net, "broadcast_presence", lambda status: calls.append(status)
    )
    t = a.net.start_presence_worker()
    assert wait_for(lambda: calls == ["online"], 5)
    a.net.stop()
    assert a.net._closing.is_set()
    t.join(2)
    assert not t.is_alive()
    time.sleep(0.2)
    assert calls == ["online"]


def test_inbound_onion_session_rejected_after_onion_disabled(peers, monkeypatch):
    a, b = peers
    s_server, s_client = socket.socketpair()
    b.net.stop_onion()  # onion disabled while the handshake was in flight
    monkeypatch.setattr(
        b.net,
        "_do_handshake_inbound",
        lambda sock, addr, onion=False: (
            a.fp,
            "alice",
            _ratchet_pair()[0],
            60717,
            b"w" * 32,
        ),
    )
    try:
        assert b.net._accept_inbound(s_server, ("127.0.0.1", 12345), True) is None
        assert b.net.sessions == {}
        assert s_server.fileno() == -1
    finally:
        for s in (s_server, s_client):
            try:
                s.close()
            except OSError:
                pass


## ---------------------------------------------------------------- decryption/flush error handling (FIX 8)


def test_flush_tolerates_pending_for_and_flush_body_exceptions(peers, monkeypatch):
    a, b = peers
    connect(a, b)
    a.storage.enqueue_outbox(proto.new_message_id(), b.fp, "queued")
    errors = []

    def fake_exception(msg, *args, **kwargs):
        errors.append(msg)

    monkeypatch.setattr(network.logger, "exception", fake_exception)
    monkeypatch.setattr(
        a.storage,
        "pending_for",
        lambda cid: (_ for _ in ()).throw(RuntimeError("db corrupt")),
    )
    a.net._flush_outbox_for(b.fp)
    assert any("Failed to read pending messages" in e for e in errors)
    assert not a.net._get_flush_lock(b.fp).locked()

    errors.clear()
    monkeypatch.setattr(a.storage, "pending_for", lambda cid: [])
    monkeypatch.setattr(
        a.net,
        "_flush_outbox_for_locked",
        lambda cid: (_ for _ in ()).throw(RuntimeError("flush boom")),
    )
    a.net._flush_outbox_for(b.fp)
    assert any("Unexpected error flushing outbox" in e for e in errors)
    assert not a.net._get_flush_lock(b.fp).locked()
