# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

"""
Network module for Redoubt
"""

import json
import os
import socket
import struct
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import contact_validation as cv
from . import crypto, ghost, ratelimit
from . import logger as logger_mod
from . import onion as onion_mod
from . import protocol as proto
from . import ratchet as ratchet_mod

logger = logger_mod.get_logger(__name__)


## Variables

DEFAULT_PORT = 60717  # generally considered ephemeral (to blend in), also leet speak for "GOT IT"

# Timeouts
CONNECT_TIMEOUT = 10  # socket timeout for TCP connection
WIRE_KEY_EXCHANGE_TIMEOUT = 10  # socket timeout for key exchange
HANDSHAKE_TIMEOUT = 10  # socket timeout for handshake completion

# Onion (Tor) timeouts: building a circuit to an onion service and every round trip through 6 relays are much
# slower than a LAN/clearnet TCP
ONION_CONNECT_TIMEOUT = 60  # CONNECT through the SOCKS proxy (circuit + introduction + rendezvous)
ONION_HANDSHAKE_TIMEOUT = 30  # wire key exchange and HELLO/HELLO_ACK over an onion connection
ONION_RETRY_INTERVAL = (
    15  # seconds between presence attempts to an onion contact with no live session (same cadence as PRESENCE_INTERVAL)
)
# every inbound onion connection comes from Tor on 127.0.0.1: ONE shared bucket, so a higher cap than a single IP
ONION_CONN_MAX_PER_WINDOW = 20

# Connection limiting
CONN_MAX_PER_IP = 5  # max number of connections an IP can have on a sliding window
CONN_WINDOW_SECONDS = 10  # sliding time window to calculate max IP connections
MAX_GLOBAL_SESSIONS = 200  # max global sessions (aggregate, for all contacts)

# Traffic size limiting
SESSION_MAX_BYTES_PER_WINDOW = 1_000_000  # max bytes received from an IP on a sliding window (1MB)
SESSION_WINDOW_SECONDS = 10  # sliding time window to calculate max bytes received (10s)
# = average of 100KB/s, plenty for 10+ msg/s and prevents DoS

# Intervals
PRESENCE_INTERVAL = 15  # seconds between PRESENCE packets to all peers
ACK_WATCHDOG_INTERVAL = (
    1  # seconds between scans for new online peers to send "pending" messages (i.e. sent but not received)
)
# seconds between outbox re-flushes for contacts with a live session
# (safety net: a flush can be skipped, see _flush_outbox_for)
OUTBOX_RETRY_INTERVAL = 30

# Adaptive RTO - keeps both ultrafast LAN environments and cross-ocean correctly tuned
RTO_MIN = 1.0  # floor: avoids pointless retries even on sub-ms LAN RTT
RTO_MAX = 60.0  # ceiling: avoids indefinite stalls on extreme links
INITIAL_RTO = 5.0  # fallback used until the first real RTT sample is collected
RTO_BACKOFF_CAP = 6  # max doubling exponent per pending message (2^6 = 64x RTO ceiling on retries)

# Bounded dedup history for dummy message ids (dummies never leave the outbox, so they need a cap)
MAX_SEEN_DUMMY_IDS = 1024

# Lock wait budgets are derived from the worst-case outbound dial + handshake duration
LOCK_WAIT_MARGIN = 10


def _connect_budget(onion: bool) -> float:
    """Worst-case duration of an outbound dial + handshake (plus margin), used as connect/flush lock wait budget.
    Does not change the actual socket timeouts themselves."""
    connect, wire, handshake = (
        (ONION_CONNECT_TIMEOUT, ONION_HANDSHAKE_TIMEOUT, ONION_HANDSHAKE_TIMEOUT)
        if onion
        else (CONNECT_TIMEOUT, WIRE_KEY_EXCHANGE_TIMEOUT, HANDSHAKE_TIMEOUT)
    )
    return connect + wire + 2 * handshake + LOCK_WAIT_MARGIN


## Exceptions


class PeerMismatch(Exception):
    """Recieved fingerprint does not match expected one"""


class OnionUnavailable(ConnectionError):
    """An onion contact was dialed while Tor is off (or not ready yet)"""


## Key exchange result


@dataclass
class KeyExchange:
    """Secrets of one wire-key establishment, reused to seed the Double Ratchet"""

    wire_key: bytes
    eph_priv: object  # my ephemeral X25519 private key (becomes the initial ratchet key)
    their_eph_raw: bytes  # peer ephemeral public key (raw)
    ikm: bytes  # dh_ee || term1 || term2: depends on ephemeral secrets, NOT derivable from static keys alone


## Session class


class Session:
    def __init__(self, sock, peer_fingerprint, ratchet, wire_key, contact_id=None):
        self.sock = sock
        self.peer_fingerprint = (
            peer_fingerprint  # the REAL fingerprint of the peer (what its packets claim and its key proves)
        )
        self.contact_id = (
            contact_id or peer_fingerprint
        )  # the contact this session belongs to (differs from the fingerprint for onion contacts)
        self.ratchet = ratchet  # Double Ratchet state (ALWAYS access it while holding self.lock)
        self.wire_key = wire_key  # ciphers entre binary frame
        # set of seen message ids, to avoid double ratchet when clearing the chat with an already seen message
        # without the other peer getting ACK (this makes them re-transmit and waste a second step, misaligning the
        # entire chain)
        self.seen_msg_ids = set()
        self._seen_dummy_ids = deque()  # FIFO of dummy ids to prune seen_msg_ids (real ids stay for the session)
        # messages already encrypted/sent on this session: a concurrent flush must not waste another ratchet step
        self.sent_msg_ids = set()
        self.lock = threading.Lock()
        self.send_lock = threading.Lock()  # serializes EVERY write on the socket
        self.alive = True

        # Adaptive RTO
        self.rtt_lock = threading.Lock()
        self.srtt = None
        self.rttvar = None
        self.rto = INITIAL_RTO

        # Size limiter
        self.rate_limiter = ratelimit.ByteRateLimiter(SESSION_MAX_BYTES_PER_WINDOW, SESSION_WINDOW_SECONDS)

    def destroy(self):
        """To call every time a session is discarded / not used"""
        with self.lock:  # zero every important key in RAM (best-effort)
            self.ratchet.destroy()

    def mark_seen(self, msg_id: str, dummy: bool = False):
        """Record a decrypted message id; dummy ids are pruned from seen_msg_ids after a bounded FIFO."""
        self.seen_msg_ids.add(msg_id)
        if not dummy:
            return
        self._seen_dummy_ids.append(msg_id)
        while len(self._seen_dummy_ids) > MAX_SEEN_DUMMY_IDS:
            self.seen_msg_ids.discard(self._seen_dummy_ids.popleft())

    def next_send_key(self):
        """Advance the sending ratchet. Returns (message_key, ratchet.Header)."""
        with self.lock:
            return self.ratchet.prepare_send()

    def update_rtt(self, sample: float):
        """Karn/Jacobson: update the RTO estimate from a genuine RTT sample (only never-retransmitted)"""
        with self.rtt_lock:
            if self.srtt is None:
                self.srtt = sample
                self.rttvar = sample / 2
            else:
                self.rttvar = 0.75 * self.rttvar + 0.25 * abs(self.srtt - sample)
                self.srtt = 0.875 * self.srtt + 0.125 * sample
            self.rto = min(RTO_MAX, max(RTO_MIN, self.srtt + 4 * self.rttvar))

    def current_rto(self) -> float:
        """Current retransmission timeout estimate for this session"""
        with self.rtt_lock:
            return self.rto

    def send(self, packet: dict):
        """
        Single entry point for every post-handshake frame written on the socket (the handshake itself writes
        directly to the socket). Includes opaque binary framing
        (JSON -> AES-256-GCM with session wire_key -> [length][nonce][ciphertext])
        Caller is responsible of adding padding before send()
        """
        data = proto.frame(packet, self.wire_key)
        with self.send_lock:
            self.sock.sendall(data)


## NetworkManager class


class NetworkManager:
    def __init__(
        self,
        identity,
        storage,
        on_message=None,
        on_status=None,
        on_statusbar_message=None,
        on_ack=None,
    ):
        self.identity = identity
        self.storage = storage
        self.on_message = on_message or (lambda *a, **k: None)
        self.on_status = on_status or (lambda *a, **k: None)
        self.on_statusbar_message = on_statusbar_message or (lambda *a, **k: None)
        self.on_ack = on_ack or (lambda *a, **k: None)

        self.sessions: dict[str, Session] = {}
        self.sessions_lock = threading.Lock()

        self._listener_sock = None
        self._stop = threading.Event()
        self.listen_port = None  # set by start_listener()

        # Onion (Tor): all None/empty while the "Use Tor/Onion network" setting is off
        self._onion_listener_sock = None
        self.onion_local_port = None  # loopback port the onion service forwards to (set by start_onion_listener())
        self._onion_socks = None  # (host, port) of Tor's SocksPort: set <=> onion contacts can be dialed
        self._onion_last_attempt: dict = {}

        self.peer_presence = {}

        # Presence fan-out (fire-and-forget): contacts with a presence attempt still running, shutdown flag
        self._presence_inflight: set = set()
        self._presence_inflight_lock = threading.Lock()
        self._closing = threading.Event()

        # Outbox flushing
        self._flush_locks: dict = {}
        self._flush_locks_guard = threading.Lock()
        # serializes clear_chat() with the check+store+encrypt+register step of a flush (never held during network I/O)
        self._outbox_state_lock = threading.RLock()

        # Outbound connect serialization per contact (two simultaneous dials could otherwise leave each side
        # keeping a different connection)
        self._connect_locks: dict = {}
        self._connect_locks_guard = threading.Lock()

        # Pending messages
        self.pending_acks: dict = {}
        self.pending_acks_lock = threading.Lock()

        # Ghost mode (per-contact cover/dummy traffic with fixed intervals)
        self._ghost_lock = threading.Lock()
        self._ghost_enabled: set = set()
        self._ghost_intervals: dict = {}
        self._ghost_next: dict = {}
        self._ghost_flush_inflight: set = set()
        self._ghost_thread = None

        # Limiting guards
        self._conn_flood_guard = ratelimit.ConnectionFloodGuard(CONN_MAX_PER_IP, CONN_WINDOW_SECONDS)
        self._onion_flood_guard = ratelimit.ConnectionFloodGuard(ONION_CONN_MAX_PER_WINDOW, CONN_WINDOW_SECONDS)
        self._session_cap = ratelimit.GlobalSessionCap(MAX_GLOBAL_SESSIONS)
        # inbound connections admitted by _listen_loop whose handshake has not finished yet (guarded by sessions_lock)
        self._pending_handshakes = 0

    ## Get & connect

    def _get_or_connect(self, contact_row) -> Session:
        """Connect to a contact and return the session"""
        # Get contact info (the first field is the contact id: the fingerprint for IPv4 contacts,
        # fingerprint + "-onion" for onion ones)
        fp, _name, ip, port, pubkey_b64 = contact_row
        onion = cv.is_onion_contact_id(fp)
        expected_fp = cv.contact_fingerprint(fp)

        # Serialize outbound connects per contact: two concurrent dials would otherwise interleave their
        # tie-breaks (each peer keeps "first installed") and both connections could end up closed.
        # Lock order: flush-lock -> connect-lock -> sessions_lock (never the reverse).
        connect_lock = self._get_connect_lock(fp)
        wait = _connect_budget(onion)
        if not connect_lock.acquire(timeout=wait):
            raise RuntimeError(f"Timed out connecting to {fp[:16]}...: another connect attempt is still running")
        try:
            # Get session if already existing (re-checked inside the connect lock)
            with self.sessions_lock:
                existing = self.sessions.get(fp)
                if existing and existing.alive:
                    return existing

            # Get contact raw PubKey
            candidate_static_pub_raw = None
            try:
                candidate_static_pub_raw = proto.unb64(pubkey_b64)
            except (TypeError, ValueError):
                candidate_static_pub_raw = None
                logger.warning(f"Contact PubKey not valid base64 ({fp[:16]}...)")

            # Try connecting to the contact: straight TCP to its IP, or through Tor's SOCKS proxy to its .onion address
            sock = self._connect_onion(fp, ip, port) if onion else self._connect_ip(fp, ip, port)

            # Try handshake
            try:
                their_fp, _their_name, ratchet, _their_listen_port, wire_key = self._do_handshake_outbound(
                    sock, candidate_static_pub_raw, contact_id=fp, onion=onion
                )
            except Exception:
                sock.close()
                raise
            if their_fp != expected_fp:  # Fingerprint mismatch
                sock.close()
                raise PeerMismatch(f"Expected {expected_fp[:16]}..., got {their_fp[:16]}...")

            # Define and install session
            session = Session(sock, their_fp, ratchet, wire_key, contact_id=fp)
            discarded = self._install_session(fp, session, is_inbound=False)
            if discarded:  # new session was discarded (old still alive)
                with self.sessions_lock:  # get old session
                    existing = self.sessions.get(fp)
                if existing is not None and existing.alive:
                    return existing
                # if no other session is alive, raise exception
                raise RuntimeError(
                    f"Session for {fp[:16]}... discarded (tie-break or contact revoked), "
                    "and no other session can be found"
                )

            self._flush_if_online(fp)  # flush outbox if online
            threading.Thread(target=self._read_loop, args=(session, ip), daemon=True).start()

            return session
        finally:
            connect_lock.release()

    def _get_connect_lock(self, contact_id: str) -> threading.Lock:
        """Get lock that serializes outbound connects for a contact"""
        with self._connect_locks_guard:
            lock = self._connect_locks.get(contact_id)
            if lock is None:
                lock = threading.Lock()
                self._connect_locks[contact_id] = lock
            return lock

    ## Connect (outbound transports)

    def _connect_ip(self, cid, ip, port):
        """Plain TCP connection to a contact's IPv4 address"""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(CONNECT_TIMEOUT)
        try:
            sock.connect((ip, port))
        except Exception as e:
            sock.close()
            if isinstance(
                e, ConnectionRefusedError
            ):  # refused = peer offline (normal); type check, not str(): Windows messages are localized
                pass  # do nothing
            else:
                self._safe_callback(
                    self.on_statusbar_message,
                    cid,
                    f"Connection to {ip}:{port} failed: {e}",
                )
            raise
        sock.settimeout(None)
        return sock

    def _connect_onion(self, cid, address, port):
        """Connection to a contact's .onion address through Tor's SOCKS proxy (Tor resolves the name, this machine
        never does)"""
        socks = self._onion_socks
        if socks is None:
            raise OnionUnavailable('Tor is off: enable "Use Tor/Onion network" in Settings to reach onion contacts')
        try:
            return onion_mod.socks5_connect(socks, address, port, ONION_CONNECT_TIMEOUT, ONION_HANDSHAKE_TIMEOUT)
        except onion_mod.SocksError as e:
            if not e.peer_offline:  # an offline onion service is normal, anything else is worth telling
                self._safe_callback(
                    self.on_statusbar_message,
                    cid,
                    f"Onion connection to {address[:12]}... failed: {e}",
                )
            raise
        except OSError as e:
            self._safe_callback(self.on_statusbar_message, cid, f"Cannot reach the Tor SOCKS proxy: {e}")
            raise

    ## Listen

    @staticmethod
    def _bind_listener(host, port):
        """Listening socket on host:port (exclusive bind on Windows, see below)"""
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                # On Windows SO_REUSEADDR lets ANOTHER process bind the same port (traffic hijack);
                # exclusive bind is the safe equivalent
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            sock.listen(20)
            sock.settimeout(1.0)
        except OSError:
            sock.close()
            raise
        return sock

    def start_listener(self, port=DEFAULT_PORT):
        """Start socket listener on a specific port and thread"""
        self.listen_port = port
        self._listener_sock = self._bind_listener("0.0.0.0", port)

        t = threading.Thread(target=self._listen_loop, daemon=True)
        t.start()
        return t

    def start_onion_listener(self, port=0) -> int:
        """Start the listener the onion service forwards to. LOOPBACK ONLY: it must be reachable through Tor and
        nothing else
        (a LAN peer must not be able to use it to skip the IP-contact checks). Returns the port actually bound"""
        if self._onion_listener_sock is not None:
            return self.onion_local_port
        sock = self._bind_listener("127.0.0.1", port)
        self._onion_listener_sock = sock
        self.onion_local_port = sock.getsockname()[1]
        threading.Thread(target=self._listen_loop, args=(sock, True), daemon=True).start()
        return self.onion_local_port

    def enable_onion_dialing(self, socks_addr):
        """Tor is ready: onion contacts can now be dialed through its SOCKS proxy"""
        self._onion_socks = tuple(socks_addr)

    @property
    def onion_ready(self) -> bool:
        return self._onion_socks is not None

    def stop_onion(self):
        """Turn the whole onion side off: no more dialing, listener closed, live onion sessions closed
        (contacts and chats are kept)"""
        self._onion_socks = None
        sock, self._onion_listener_sock = self._onion_listener_sock, None
        self.onion_local_port = None
        if sock is not None:
            try:
                sock.shutdown(
                    socket.SHUT_RDWR
                )  # close() alone leaves the kernel socket accepting while another thread sits in accept()
            except OSError:
                # not supported / already down on some platforms: close() below still ends it,
                # at worst after the accept timeout
                pass
            try:
                sock.close()
            except OSError:
                logger.exception("OS Error: onion listener close()")
        with self.sessions_lock:
            doomed = [s for cid, s in self.sessions.items() if cv.is_onion_contact_id(cid)]
        for s in doomed:  # their _read_loop notices, cleans up and reports the contact offline
            s.alive = False
            s.destroy()
            try:
                s.sock.shutdown(socket.SHUT_RDWR)  # close() alone would not wake a thread blocked in recv()
            except OSError:
                pass
            try:
                s.sock.close()
            except OSError:
                pass
        self._onion_last_attempt.clear()

    def _onion_due(self, cid) -> bool:
        """Should presence try this onion contact now? Never while Tor is off; with no live session, at most every
        ONION_RETRY_INTERVAL.
        Read-only: the caller records the attempt only when it actually starts one."""
        if self._onion_socks is None:
            return False
        with self.sessions_lock:
            live = self.sessions.get(cid)
        if live is not None and live.alive:
            return True  # a live session: presence is just a write
        now = time.monotonic()
        last = self._onion_last_attempt.get(cid)
        if last is not None and now - last < ONION_RETRY_INTERVAL:  # early return is clearer
            return False
        return True

    def _mark_onion_attempt(self, cid):
        """Record the start of an onion connect attempt (no-op when a live session already makes presence a plain
        write)"""
        with self.sessions_lock:
            live = self.sessions.get(cid)
        if live is not None and live.alive:
            return
        self._onion_last_attempt[cid] = time.monotonic()

    def _listen_loop(self, listener=None, onion=False):
        """Loop for socket connection listening (the classic IP listener, or the loopback one behind the onion
        service)"""
        listener = listener or self._listener_sock
        guard = self._onion_flood_guard if onion else self._conn_flood_guard
        origin = (
            "onion service" if onion else None
        )  # an onion peer has no address of its own: Tor connects from 127.0.0.1
        while not self._stop.is_set():  # not stopped
            if listener is None or (onion and self._onion_listener_sock is not listener):
                break
            try:  # try accepting any connection
                conn, addr = listener.accept()
            except TimeoutError:  # no connection tried. Not a problem, restart
                continue
            except (
                ConnectionAbortedError,
                ConnectionResetError,
            ):  # peer gone before accept(): not fatal (common on Windows, ECONNABORTED on Linux)
                continue
            except OSError:
                if onion and self._onion_listener_sock is not listener:  # closed by stop_onion(): expected
                    break
                logger.exception("OS error in _listen_loop: conn, addr = listener.accept()")
                break

            # Re-check after accept(): stop()/stop_onion() may have raced with the accepted connection
            if self._stop.is_set() or (onion and self._onion_listener_sock is not listener):
                try:
                    conn.close()
                except OSError:
                    pass
                if self._stop.is_set() or onion:
                    break
                continue

            # Per-IP connection flood protection
            if not guard.allow(addr[0]):
                logger.warning(
                    f"Connection flood protection: too many tried connections from {origin or addr[0]}, "
                    "new connection dropped"
                )
                try:  # close connection
                    conn.close()
                except OSError:
                    pass
                continue

            # Global session flood protection: handshakes still running count too, otherwise a burst of connections
            # all pass the check before any of them reaches _install_session()
            with self.sessions_lock:
                admitted = self._session_cap.allow(len(self.sessions) + self._pending_handshakes)
                if admitted:
                    self._pending_handshakes += 1
            if not admitted:
                logger.warning(
                    f"Global session cap ({MAX_GLOBAL_SESSIONS}) reached, inbound from {origin or addr[0]} "
                    "dropped pre-handshake"
                )
                try:
                    conn.close()
                except OSError:
                    pass
                continue

            threading.Thread(target=self._handle_inbound, args=(conn, addr, onion, True), daemon=True).start()

    ## Wire key

    def _establish_wire_key_candidates(
        self,
        sock,
        candidate_pubkeys_raw: list[bytes],
        timeout=WIRE_KEY_EXCHANGE_TIMEOUT,
    ):
        """
        Like _establish_wire_key, but it calculates a KeyExchange for all possible contacts
        (e.g. in the case of duplicated IPs with LANs). Returns (fingerprint, KeyExchange)
        pairs: decrypting with one of these only proves someone KNOWN completed the
        handshake, not WHICH known contact. Callers must bind the fingerprint that
        actually wins to whatever identity the HELLO payload later claims.
        """
        if not candidate_pubkeys_raw:
            raise PeerMismatch("Cannot establish authenticated wire key: no peer PubKey available")

        # Generate and send ephemeral PubKey
        eph_priv = crypto.generate_x25519_keypair()
        eph_pub_raw = crypto.public_key_to_raw(eph_priv.public_key())
        sock.sendall(eph_pub_raw)

        # Get peer PubKey
        their_eph_raw = proto.recv_exact(sock, 32, timeout=timeout)
        if their_eph_raw is None:
            raise proto.InvalidPacket("Wire key exchange timeout")
        their_eph_pub = crypto.public_key_from_raw(their_eph_raw)

        # Calculate eph-eph and static-eph shared secrets
        dh_ee = crypto.x25519_shared_secret(eph_priv, their_eph_pub)
        dh_se = crypto.x25519_shared_secret(self.identity.private_key, their_eph_pub)

        candidates = []
        for cand_raw in candidate_pubkeys_raw:
            try:
                peer_static_pub = crypto.public_key_from_raw(cand_raw)
                # Compute last shared secret (inside the try: a corrupt/low-order stored key must not abort the loop)
                dh_es = crypto.x25519_shared_secret(eph_priv, peer_static_pub)
            except Exception:
                logger.exception("Can't derive candidate PubKey from raw bytes")
                continue

            wire_key = crypto.derive_wire_key(dh_ee, dh_es, dh_se)
            candidates.append(
                (
                    crypto.fingerprint_of(cand_raw),
                    KeyExchange(wire_key, eph_priv, their_eph_raw, dh_ee + dh_es + dh_se),
                )
            )

        if not candidates:
            raise PeerMismatch("Cannot establish authenticated wire key: no valid peer PubKey available")
        return candidates

    def _read_packet_multi_key(self, sock, candidates: list[tuple[str, KeyExchange]], timeout=HANDSHAKE_TIMEOUT):
        """
        Like proto.read_packet but tries more (fingerprint, wire_key) candidates on the
        same frame. Returns (packet, KeyExchange, authenticated_fp): authenticated_fp is the
        fingerprint of the SPECIFIC candidate whose static key produced the decrypting
        wire key. This is the cryptographically proven identity of the sender, callers
        MUST check it against whatever identity the packet itself later claims, never
        trust the packet's own fields alone.
        """
        raw_len = proto.recv_exact(sock, 4)
        if raw_len is None:  # no lenght
            return None

        length = struct.unpack(">I", raw_len)[0]
        if length > proto.MAX_FRAME_SIZE:
            raise proto.InvalidPacket("Packet exceeds the maximum allowed size")

        raw = proto.recv_exact(sock, length, timeout=timeout)
        if raw is None:
            return None
        if len(raw) < proto.WIRE_NONCE_SIZE:
            raise proto.InvalidPacket("Frame is too short")

        nonce, ciphertext = raw[: proto.WIRE_NONCE_SIZE], raw[proto.WIRE_NONCE_SIZE :]

        for fp, kx in candidates:
            wk = kx.wire_key
            try:  # try decrypting with a candidate wire key
                data = AESGCM(wk).decrypt(nonce, ciphertext, None)
                packet = json.loads(data.decode("utf-8"))
                proto.validate_packet(packet)
            except Exception:  # noqa: BLE001 # nosec B112 # wrong candidate, not an error, no logging
                continue
            return packet, kx, fp  # found

        raise proto.InvalidPacket("No candidate key could decrypt HELLO (unknown sender or IP not recognized)")

    def _establish_wire_key(
        self,
        sock,
        candidate_static_pub_raw: bytes,
        is_initiator: bool,
        timeout=WIRE_KEY_EXCHANGE_TIMEOUT,
    ):
        """
        Establishes an authenticated wire key and returns a KeyExchange (wire key + ephemeral secrets for the ratchet).
        Requires both peers have eachother's Public Keys.
        Otherwise will raise PeerMismatch
        """

        if candidate_static_pub_raw is None:  # no key passed
            raise PeerMismatch("Cannot establish authenticated wire key: no peer PubKey available")

        # Generate ephemeral X25519 keypair
        eph_priv = crypto.generate_x25519_keypair()
        eph_pub_raw = crypto.public_key_to_raw(eph_priv.public_key())

        # Send raw PubKey
        sock.sendall(eph_pub_raw)

        # Receive peer ephemeral key
        their_eph_raw = proto.recv_exact(sock, 32, timeout=timeout)

        if their_eph_raw is None:  # timeout, 32 bytes not received
            raise proto.InvalidPacket("wire key exchange timeout")

        their_eph_pub = crypto.public_key_from_raw(their_eph_raw)

        # Calculation of 1st shared secret (MyEphPriv x TheirEphPub)
        dh_ee = crypto.x25519_shared_secret(eph_priv, their_eph_pub)

        # Calculation of 2nd shared secret (MyStaticPriv x TheirEphPub)
        dh_se = crypto.x25519_shared_secret(self.identity.private_key, their_eph_pub)

        # Get TheirPubKey
        peer_static_pub = crypto.public_key_from_raw(candidate_static_pub_raw)

        # Calculation of 3rd shared secret (MyEphPriv x TheirStaticPub)
        dh_es = crypto.x25519_shared_secret(eph_priv, peer_static_pub)

        # Deterministic ordering
        if is_initiator:
            term1 = dh_se
            term2 = dh_es
        else:
            term1 = dh_es
            term2 = dh_se

        # Get final wire key
        wire_key = crypto.derive_wire_key(dh_ee, term1, term2)

        return KeyExchange(wire_key, eph_priv, their_eph_raw, dh_ee + term1 + term2)

    ## Handshake

    def _do_handshake_outbound(self, sock, candidate_static_pub_raw: bytes, contact_id=None, onion=False):
        """Prepare and initiate handshake (contact_id: the contact we dialed, defaults to the fingerprint the peer
        announces)"""
        wire_timeout = ONION_HANDSHAKE_TIMEOUT if onion else WIRE_KEY_EXCHANGE_TIMEOUT
        hello_timeout = ONION_HANDSHAKE_TIMEOUT if onion else HANDSHAKE_TIMEOUT

        # Establish wire key
        kx = self._establish_wire_key(sock, candidate_static_pub_raw, is_initiator=True, timeout=wire_timeout)
        wire_key = kx.wire_key

        nonce_mine = os.urandom(16)

        # Build hello
        hello = proto.build_hello(
            "HELLO",
            self.identity.public_key_raw,
            self.identity.fingerprint,
            nonce_mine,
            self.identity.name_short_fp,
            self.listen_port,
        )

        sock.sendall(proto.frame(proto.add_padding(hello), wire_key))

        # Try to receive HELLO_ACK
        sock.settimeout(hello_timeout)
        try:
            ack, _ = proto.read_packet(sock, wire_key, timeout=hello_timeout)
        finally:
            sock.settimeout(None)

        if ack is None:
            raise proto.InvalidPacket("Failed Handshake: HELLO_ACK missing")
        elif ack["type"] != "HELLO_ACK":
            raise proto.InvalidPacket("Failed Handshake: peer did not HELLO_ACK")

        # Check contact exists
        if self.storage.get_contact(contact_id or ack["fingerprint"]) is None:
            raise PeerMismatch(f"Peer is not in the contact list: {ack['fingerprint'][:16]}...")

        return (
            *self._finalize_handshake(ack, nonce_mine, kx, is_initiator=True, contact_id=contact_id),
            wire_key,
        )

    def _do_handshake_inbound(self, sock, addr, onion=False):
        """Prepare to receive handshake. From an IP the candidates are the contacts saved with that IP; from the
        onion service there is no source address to narrow them down (Tor connects from 127.0.0.1), so they are ALL
        the onion contacts"""
        if onion:
            candidates = self.storage.get_onion_contacts()
            origin = "the onion service"
        else:
            candidates = [row for row in self.storage.get_contact_by_ip(addr[0]) if not cv.is_onion_contact_id(row[0])]
            origin = addr[0]
        wire_timeout = ONION_HANDSHAKE_TIMEOUT if onion else WIRE_KEY_EXCHANGE_TIMEOUT
        hello_timeout = ONION_HANDSHAKE_TIMEOUT if onion else HANDSHAKE_TIMEOUT

        candidate_pubkeys = []
        for row in candidates:
            try:
                candidate_pubkeys.append(proto.unb64(row[4]))
            except Exception:
                logger.exception(f"Stored public key for {origin} is invalid")

        # Establish every possible candidate wire key
        candidates = self._establish_wire_key_candidates(sock, candidate_pubkeys, timeout=wire_timeout)

        sock.settimeout(hello_timeout)
        try:
            result = self._read_packet_multi_key(sock, candidates, timeout=hello_timeout)
        finally:
            sock.settimeout(None)

        if result is None:
            raise proto.InvalidPacket("Failed Handshake: HELLO missing")
        hello, kx, authenticated_fp = result
        wire_key = kx.wire_key

        if hello["type"] != "HELLO":
            raise proto.InvalidPacket("Failed Handshake: peer did not HELLO")

        # FP Cross-check (claimed vs "won" candidate)
        if hello["fingerprint"] != authenticated_fp:
            raise PeerMismatch(
                f"HELLO claims fingerprint {hello['fingerprint'][:16]}... but the wire "
                f"key was authenticated by {authenticated_fp[:16]}..., refusing"
            )

        contact_id = cv.make_contact_id(
            hello["fingerprint"], onion
        )  # the contact of THIS transport (the same key may be saved as IP and as onion contact)
        if self.storage.get_contact(contact_id) is None:
            raise PeerMismatch(f"Peer is not in the contact list: {hello['fingerprint'][:16]}...")

        # Build and send HELLO_ACK
        nonce_mine = os.urandom(16)
        ack = proto.build_hello(
            "HELLO_ACK",
            self.identity.public_key_raw,
            self.identity.fingerprint,
            nonce_mine,
            self.identity.name_short_fp,
            self.listen_port,
        )
        sock.sendall(proto.frame(proto.add_padding(ack), wire_key))

        return (
            *self._finalize_handshake(hello, nonce_mine, kx, is_initiator=False, contact_id=contact_id),
            wire_key,
        )

    def _finalize_handshake(
        self,
        their_packet,
        my_nonce,
        kx: KeyExchange,
        is_initiator: bool,
        contact_id=None,
    ):
        """Finalize handshake: derive the root key and build the Double Ratchet"""

        their_pub_raw = proto.unb64(their_packet["identity_pub"])
        their_fp = their_packet["fingerprint"]

        # Fingerprint/PubKey check
        if crypto.fingerprint_of(their_pub_raw) != their_fp:
            raise proto.InvalidPacket(f"Fingerprint/pubkey mismatch for {their_fp[:16]}")

        # Check contact exists
        if self.storage.get_contact(contact_id or their_fp) is None:
            raise PeerMismatch("Fingerprint was not found in contacts")

        # Order nonces deterministically
        their_nonce = proto.unb64(their_packet["session_nonce"])
        nonce_a, nonce_b = sorted([my_nonce, their_nonce])

        # Root key from the SAME secrets as the wire key (ephemeral-ephemeral + both static-ephemeral DHs):
        # a stolen static identity key alone is NOT enough to recompute it (the ephemeral private keys are not stored)
        root = crypto.derive_root_key(kx.ikm, nonce_a, nonce_b)

        if is_initiator:
            ratchet = ratchet_mod.DoubleRatchet.initiator(root, kx.eph_priv, kx.their_eph_raw)
        else:
            ratchet = ratchet_mod.DoubleRatchet.responder(root, kx.eph_priv, kx.their_eph_raw)

        return (
            their_fp,
            their_packet.get("name", their_fp[:16]),
            ratchet,
            their_packet["listen_port"],
        )

    def _flush_if_online(self, contact_id: str):
        """To only use when we know a peer is online (flushes "pending messages" outbox)"""
        if self._ghost_active(contact_id):
            return  # Ghost mode sends pending messages in the next scheduled slot instead
        if self.storage.has_pending(contact_id):
            threading.Thread(target=self._flush_outbox_for, args=(contact_id,), daemon=True).start()

    ## Ghost mode (cover/dummy traffic)

    def _ghost_active(self, contact_id: str) -> bool:
        with self._ghost_lock:
            return contact_id in self._ghost_enabled

    def set_ghost_interval(self, contact_id: str, interval_seconds):
        """Enable/disable per-contact Ghost mode and schedule it at a fixed interval (0 = OFF)."""
        interval = ghost.normalize_interval(interval_seconds)
        start_worker = False
        with self._ghost_lock:
            if interval > 0:
                self._ghost_enabled.add(contact_id)
                self._ghost_intervals[contact_id] = interval
                self._ghost_next[contact_id] = time.monotonic() + interval
                if not self._stop.is_set() and (self._ghost_thread is None or not self._ghost_thread.is_alive()):
                    start_worker = True
            else:
                self._ghost_enabled.discard(contact_id)
                self._ghost_intervals.pop(contact_id, None)
                self._ghost_next.pop(contact_id, None)
            if start_worker:
                self._ghost_thread = threading.Thread(target=self._ghost_loop, daemon=True, name="redoubt-ghost")
                self._ghost_thread.start()
        if not interval:
            self._flush_if_online(contact_id)  # Ghost OFF: deliver anything that was waiting

    def set_ghost_mode(self, contact_id: str, enabled):
        """Compatibility helper: bool toggles ON (10s)/OFF, numeric values set the interval."""
        if isinstance(enabled, bool):
            enabled = ghost.DEFAULT_GHOST_INTERVAL if enabled else 0
        self.set_ghost_interval(contact_id, enabled)

    def _has_unsent_pending(self, contact_id: str) -> bool:
        """True when the contact has an outbox message not yet sent on the current live session."""
        try:
            pending = self.storage.pending_for(contact_id)
        except Exception:
            logger.exception(f"Failed to read pending messages for {contact_id[:16]}...")
            return False
        if not pending:
            return False
        with self.sessions_lock:
            session = self.sessions.get(contact_id)
        if session is None or not session.alive:
            return True
        for msg_id, _text in pending:
            if msg_id in session.sent_msg_ids:
                continue
            with self.pending_acks_lock:
                existing = self.pending_acks.get(msg_id)
            if existing is not None and existing["session"] is session and existing["session"].alive:
                continue
            return True
        return False

    def _ghost_send_pending(self, contact_id: str):
        """Send one pending real message in place of a dummy packet (at most one per ghost slot)."""
        with self.sessions_lock:
            session = self.sessions.get(contact_id)
            if session is None or not session.alive:
                return
        flush_lock = self._get_flush_lock(contact_id)
        with self._ghost_lock:
            if contact_id in self._ghost_flush_inflight or flush_lock.locked():
                return
            self._ghost_flush_inflight.add(contact_id)

        def worker():
            try:
                self._flush_outbox_for(contact_id, limit=1)
            finally:
                with self._ghost_lock:
                    self._ghost_flush_inflight.discard(contact_id)

        threading.Thread(target=worker, daemon=True).start()

    def _ghost_loop(self):
        """Scheduler for Ghost traffic: fixed intervals, real pending message instead of dummy when available."""
        while not self._stop.is_set():
            if self._stop.wait(ghost.TICK_SECONDS):
                break
            if self._closing.is_set():
                continue
            now = time.monotonic()
            due = []
            with self._ghost_lock:
                for cid in list(self._ghost_enabled):
                    interval = self._ghost_intervals.get(cid)
                    if not interval:
                        continue
                    deadline = self._ghost_next.get(cid)
                    if deadline is None:
                        deadline = now + interval
                        self._ghost_next[cid] = deadline
                    if deadline <= now:
                        due.append(cid)
            for cid in due:
                with self._ghost_lock:
                    if cid not in self._ghost_enabled:
                        continue  # disabled after due was collected: do not send a dummy for it
                try:
                    if self._has_unsent_pending(cid):
                        self._ghost_send_pending(cid)
                    else:
                        self._send_dummy_to(cid)
                except Exception:
                    logger.exception(f"Ghost traffic send to {cid[:16]}... failed")
                with self._ghost_lock:
                    interval = self._ghost_intervals.get(cid)
                    if cid in self._ghost_enabled and interval:
                        self._ghost_next[cid] = time.monotonic() + interval
                    else:
                        self._ghost_next.pop(cid, None)

    def _send_dummy_to(self, contact_id: str) -> bool:
        """Send one cover MESSAGE on an already-live session. Never stored in history/outbox, never shown in UI."""
        if self._closing.is_set() or self._stop.is_set() or not self._ghost_active(contact_id):
            return False
        with self.sessions_lock:
            session = self.sessions.get(contact_id)
            session_alive = session is not None and session.alive
        if not session_alive:
            return False
        if self.storage.get_contact(contact_id) is None:
            return False

        msg_id = proto.new_message_id()
        timestamp = proto.now_ms()
        plaintext = ghost.build_dummy_payload()

        with session.lock:
            if not session.alive:
                return False
            try:
                mk, header = session.ratchet.prepare_send()
            except ratchet_mod.RatchetError:
                session.alive = False
                return False

        partial = {
            "type": "MESSAGE",
            "id": msg_id,
            "sender": self.identity.fingerprint,
            "timestamp": timestamp,
            "chain_index": header.n,
            "dh": proto.b64(header.dh),
            "pn": header.pn,
        }
        aad = proto.message_aad(partial)
        try:
            nonce, ct = crypto.encrypt_message(mk, plaintext, aad)
            packet = proto.build_message(
                msg_id,
                self.identity.fingerprint,
                timestamp,
                nonce,
                ct,
                header.n,
                header.dh,
                header.pn,
            )
            packet = proto.add_padding(packet)
        except Exception:
            logger.exception(f"Cannot build ghost packet for {contact_id[:16]}...")
            return False

        with self.pending_acks_lock:
            self.pending_acks[msg_id] = {
                "contact_id": contact_id,
                "packet": packet,
                "sent_at": time.time(),
                "session": session,
                "retries": 0,
                "dummy": True,
            }
        try:
            session.send(packet)
        except OSError as e:
            with self.pending_acks_lock:
                self.pending_acks.pop(msg_id, None)
            session.alive = False
            logger.warning(f"OS Error: sending ghost message to {contact_id[:16]}... failed: {e}")
            return False
        return True

    ## Presence

    def send_presence(self, contact, status, connect=True):
        """
        Send presence to a specific contact (fire-and-forget: no reply is awaited).
        connect=False only uses an already-live session: nothing is opened, nothing can block on a handshake
        """
        try:
            if connect:
                session = self._get_or_connect(contact)
            else:
                with self.sessions_lock:
                    session = self.sessions.get(contact[0])
                if session is None or not session.alive:
                    return

            # Create packet and send
            packet = proto.build_presence("PRESENCE", self.identity.fingerprint, status)

            session.send(proto.add_padding(packet))

        except Exception:  # noqa: BLE001 - best-effort presence: mark offline
            if connect:
                self._safe_callback(self.on_status, contact[0], "offline")

    def _presence_task(self, contact, status, connect, owns_inflight=True):
        """Worker of broadcast_presence (one thread per contact)"""
        try:
            if status == "online" and self._closing.is_set():
                return  # never announce "online" after shutdown began
            self.send_presence(contact, status, connect=connect)
        finally:
            if owns_inflight:  # an offline send may run alongside an already in-flight online attempt
                with self._presence_inflight_lock:
                    self._presence_inflight.discard(contact[0])

    def broadcast_presence(self, status, wait=None):
        """
        Send presence to all contacts in PARALLEL, one thread per contact, treating packets as fire-and-forget
        (like UDP: a slow/unreachable peer never delays the others nor the caller).
        - "online": may open new sessions. A contact whose previous attempt is still running is skipped (no thread
          pile-up)
        - "offline": only uses already-live sessions (a new handshake just to say goodbye is useless)
        wait=None returns immediately; wait=<seconds> joins workers up to that GLOBAL deadline (shutdown use)
        """
        connect = status != "offline"
        if not connect:
            self._closing.set()

        workers = []
        for contact in self.storage.list_contacts():
            fp = contact[0]
            with self._presence_inflight_lock:
                already_inflight = fp in self._presence_inflight
                if already_inflight and connect:
                    continue  # only "online" dials: never pile up a second attempt
                onion_dial = connect and cv.is_onion_contact_id(fp)
                if onion_dial and not self._onion_due(fp):
                    continue  # Tor is off, or this onion contact was tried too recently
                if not already_inflight:
                    self._presence_inflight.add(fp)
            if onion_dial:
                self._mark_onion_attempt(fp)  # only a real launched dial counts, never a skipped/superseded tick
            # "offline" must still reach live peers even if an "online" broadcast is in flight for them
            t = threading.Thread(
                target=self._presence_task,
                args=(contact, status, connect, not already_inflight),
                daemon=True,
            )
            t.start()
            workers.append(t)

        if wait is not None:
            deadline = time.monotonic() + wait
            for t in workers:
                t.join(max(0.0, deadline - time.monotonic()))

    def _presence_loop(self):
        """Loop to regularly send presence packets to all peers"""
        if self._stop.wait(1):  # wait for listener at first broadcast
            return

        try:  # send inital presence to all contacts
            if not (self._stop.is_set() or self._closing.is_set()):
                self.broadcast_presence("online")
        except Exception:
            logger.exception("Initial broadcast_presence failed")

        while not self._stop.is_set():  # if network is still up
            if self._stop.wait(PRESENCE_INTERVAL):  # wait some time before another presence
                break
            if self._stop.is_set() or self._closing.is_set():
                break
            try:  # send periodical preence to all contacts
                self.broadcast_presence("online")
            except Exception:
                logger.exception("Periodical broadcast_presence failed")

    def start_presence_worker(self):
        """Start worker to regularly send presence packets to all peers"""
        t = threading.Thread(target=self._presence_loop, daemon=True)
        t.start()
        return t

    @staticmethod
    def _safe_callback(callback, *args):
        """Call a UI callback without letting its exceptions reach the network threads: a UI error (e.g. a closed screen
        during shutdown) must not kill a reader thread and leave a half-dead session behind"""
        try:
            callback(*args)
        except Exception:
            logger.exception(f"UI callback {getattr(callback, '__name__', callback)!r} raised, ignored")

    def _handle_presence(self, session, packet, reply=True):
        """Handle presence response to inform the peer of our presence by acknowledging its PRESENCE packet"""

        if packet["sender"] != session.peer_fingerprint:  # session fingerprint doesn't match sender's fingerprint
            self._safe_callback(
                self.on_statusbar_message,
                packet["sender"],
                f"Presence mismatch: expected {session.peer_fingerprint[:16]}",
            )
            return

        fp = session.contact_id

        # Save presence
        self.peer_presence[fp] = time.time()
        self._safe_callback(self.on_status, fp, packet["status"])

        if packet["status"] == "online":  # if online, send all pending messages
            self._flush_if_online(fp)

            if reply:  # if reply=True (i.e a PRESENCE packet), send back a PRESENCE_ACK
                try:
                    ack = proto.build_presence("PRESENCE_ACK", self.identity.fingerprint, "online")
                    session.send(proto.add_padding(ack))
                except OSError:
                    logger.exception("OS error in _handle_presence: session.send(proto.add_padding(ack))")

    ## Session management

    def _install_session(self, fp: str, new_session: "Session", is_inbound: bool) -> bool:
        """
        Register new_session as the current session for fp.
        If a live session already exists for fp, a deterministic tie-break is required:
        the peer with the lexicographically greater fingerprint always keeps its OUTBOUND
        connection, while the peer with the lexicographically smaller
        fingerprint always keeps its INBOUND connection.
        Returns True if the NEW session was discarded (the caller must not start
        its read_loop, as the session has already been closed).
        """
        # Calculate my preference (from the real fingerprints: both ends must reach the same decision whatever the
        # transport)
        i_prefer_inbound = self.identity.fingerprint < cv.contact_fingerprint(fp)
        new_is_preferred = is_inbound == i_prefer_inbound

        with self.sessions_lock:
            # Get old session
            old = self.sessions.get(fp)
            old_is_alive = old is not None and old is not new_session and old.alive
            # Onion was disabled while the handshake was in flight: never install an onion session
            if cv.is_onion_contact_id(fp) and self._onion_socks is None:
                to_close = new_session
                new_was_discarded = True
                logger.warning(f"Onion disabled, discarding new session for {fp[:16]}...")
            # If the contact was revoked while the handshake was running: never install (pairs with drop_contact())
            elif self.storage.get_contact(fp) is None:
                to_close = new_session
                new_was_discarded = True
                logger.warning(f"Contact {fp[:16]}... no longer in contacts (revoked?), discarding new session")
            # If alive and don't need another session
            elif old_is_alive and not new_is_preferred:
                to_close = new_session
                new_was_discarded = True
            # If not alive and doesn't allow anymore sessions (cap)
            elif not old_is_alive and fp not in self.sessions and not self._session_cap.allow(len(self.sessions)):
                to_close = new_session
                new_was_discarded = True
                logger.warning(
                    f"Global session cap ({MAX_GLOBAL_SESSIONS}) reached, discarding session for {fp[:16]}..."
                )
            else:
                self.sessions[fp] = new_session
                to_close = old if old_is_alive else None
                new_was_discarded = False

        if to_close is not None:  # if we need to close some session
            to_close.alive = False
            to_close.destroy()
            try:  # send close-old-session request packet
                to_close.send(proto.add_padding(proto.build_close(self.identity.fingerprint)))
            except OSError:
                logger.exception(
                    "OS error in _install_session: "
                    "to_close.send(proto.add_padding(proto.build_close(self.identity.fingerprint)))"
                )
            try:  # shutdown() first: close() alone does not wake a thread blocked in recv()
                to_close.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:  # close session
                to_close.sock.close()
            except OSError:
                logger.exception("OS error in _install_session: to_close.sock.close()")

        return new_was_discarded

    ## Contact revocation

    def clear_chat(self, contact_id: str):
        """
        Clear the chat of a contact: history AND outbox, and stop every retransmission of its unacknowledged messages.
        Whatever was never delivered is NOT sent (again). A message already past the last outbox check may still be
        delivered once; the peer's ratchet tolerates the gap (skipped keys). Safe to call from any thread, never does
        network I/O.
        """
        with self._outbox_state_lock:
            self.storage.clear_history(contact_id)  # messages + outbox in one transaction
            with self.pending_acks_lock:  # no more retransmissions for this contact
                for mid in [m for m, e in self.pending_acks.items() if e["contact_id"] == contact_id]:
                    del self.pending_acks[mid]

    def drop_contact(self, contact_id: str):
        """
        Forget a contact at runtime: kill its live session, wipe its Double Ratchet and discard its in-RAM state.
        Meant to be called by the UI AFTER the contact was deleted from storage (delete -> drop -> delete again):
        once the row is gone no handshake can succeed anymore (see _install_session), and the second delete
        removes whatever in-flight threads stored between the first delete and this call.
        Safe to call from any thread. Never blocks for long (socket timeout capped at 1s).
        """
        fp = contact_id

        with self.sessions_lock:
            session = self.sessions.pop(fp, None)

        if session is not None:
            session.alive = False
            session.destroy()  # zero ratchet key material (best-effort)
            try:  # best-effort goodbye, short timeout: we may be on the UI thread
                session.sock.settimeout(1.0)
                session.send(proto.add_padding(proto.build_close(self.identity.fingerprint)))
            except OSError:
                logger.warning(f"Could not send CLOSE to revoked contact {fp[:16]}...")
            # close() alone does NOT wake a thread blocked in recv() on Linux; shutdown() does
            # (the _read_loop then exits by itself)
            try:
                session.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # already disconnected / not connected: nothing to wake up
            try:
                session.sock.close()
            except OSError:
                logger.warning(f"OS error closing socket of revoked contact {fp[:16]}...")

        with self.pending_acks_lock:  # no more retransmissions for this contact
            for mid in [m for m, e in self.pending_acks.items() if e["contact_id"] == fp]:
                del self.pending_acks[mid]

        with self._flush_locks_guard:
            self._flush_locks.pop(fp, None)

        self.peer_presence.pop(fp, None)

        with self._ghost_lock:
            self._ghost_enabled.discard(fp)
            self._ghost_intervals.pop(fp, None)
            self._ghost_next.pop(fp, None)
            self._ghost_flush_inflight.discard(fp)

    ## Read & inbound

    def _handle_inbound(self, sock, addr, onion=False, reserved=False):
        """Handle inbound traffic and sessions. reserved=True: _listen_loop counted this connection in
        _pending_handshakes"""
        try:
            session = self._accept_inbound(sock, addr, onion)
        finally:
            if reserved:  # handshake over (installed, discarded or failed): it is a session now, or nothing
                with self.sessions_lock:
                    self._pending_handshakes = max(0, self._pending_handshakes - 1)
        if session is None:
            return

        # Set as online, send pending messages and read
        cid = session.contact_id
        self._safe_callback(self.on_status, cid, "online")
        self._flush_if_online(cid)
        self._read_loop(session, None if onion else addr[0])  # no meaningful peer address behind an onion connection

    def _accept_inbound(self, sock, addr, onion=False):
        """Inbound handshake + session installation. Returns the installed Session, or None if the connection was
        refused/discarded"""
        origin = "onion service" if onion else addr[0]
        keep_sock = False
        try:
            try:  # try getting inbound handshake
                their_fp, _their_name, ratchet, _their_listen_port, wire_key = self._do_handshake_inbound(
                    sock, addr, onion=onion
                )
            except (proto.InvalidPacket, PeerMismatch, OSError) as e:
                self._safe_callback(
                    self.on_statusbar_message,
                    "?",
                    f"Failed handshake from {origin}: {e}",
                )
                return None
            except Exception as e:
                logger.exception(f"Unexpected error during inbound handshake from {origin}")
                self._safe_callback(
                    self.on_statusbar_message,
                    "?",
                    f"Unexpected error handling {origin}: {e}",
                )
                return None

            # Get contact from fingerprint (and transport)
            cid = cv.make_contact_id(their_fp, onion)
            contact = self.storage.get_contact(cid)
            if contact is None:
                self._safe_callback(
                    self.on_statusbar_message,
                    cid,
                    "Tried handshake but not in contact list",
                )

            # Install session (new if neeeded)
            session = Session(sock, their_fp, ratchet, wire_key, contact_id=cid)
            discarded = self._install_session(cid, session, is_inbound=True)
            if discarded:  # old session is mantained
                return None
            keep_sock = True  # the installed session owns the socket now
            return session
        finally:
            if not keep_sock:
                try:
                    sock.close()
                except OSError:
                    pass

    def _handle_incoming_message(self, session: Session, packet: dict, peer_ip: str):
        """Handle incoming packets, specifically messages"""
        if packet["sender"] != session.peer_fingerprint:
            self._safe_callback(
                self.on_statusbar_message,
                packet["sender"],
                f"Sender mismatch: expected {session.peer_fingerprint[:16]}",
            )
            return

        msg_id = packet["id"]

        if (
            self.storage.message_exists(msg_id) or msg_id in session.seen_msg_ids
        ):  # if already seen but retransmitted (e.g. lost MESSAGE_ACK)
            try:  # ack but don't re-read
                session.send(proto.add_padding(proto.build_message_ack(msg_id, self.identity.fingerprint)))
            except OSError:
                logger.exception(
                    "OS error in _handle_incoming_message: "
                    "session.send(proto.add_padding(proto.build_message_ack(msg_id, self.identity.fingerprint)))"
                )
            return

        header = ratchet_mod.Header(proto.unb64(packet["dh"]), packet["pn"], packet["chain_index"])
        aad = proto.message_aad(packet)

        # prepare -> decrypt -> commit under the session lock: the receive step can also change the SENDING chain
        # (DH step), so it must not interleave with next_send_key()
        with session.lock:
            if not session.alive:
                return
            try:  # candidate step(s), not yet committed
                mk, commit = session.ratchet.prepare_receive(header)
            except ratchet_mod.RatchetError as e:
                self._safe_callback(
                    self.on_statusbar_message,
                    session.contact_id,
                    "chain desync beyond recovery, session closed",
                )
                logger.warning(
                    f"Ratchet error from {session.contact_id[:16]}...: {e} "
                    f"(chain_index {packet['chain_index']}), killing session"
                )
                session.alive = False  # force a clean reconnect/re-handshake instead of stalling forever
                return

            try:  # try decrypting
                plaintext = crypto.decrypt_message(
                    mk,
                    proto.unb64(packet["nonce"]),
                    proto.unb64(packet["ciphertext"]),
                    aad,
                )
            except Exception:  # unable, could be corrupted or modified: ratchet state is untouched
                self._safe_callback(
                    self.on_statusbar_message,
                    session.contact_id,
                    "cannot decipher message, dropped",
                )
                logger.exception(f"Cannot decipher message from {session.contact_id[:16]}..., dropped")
                return

            is_dummy = ghost.is_dummy_payload(plaintext)

            if not is_dummy:
                try:  # persist BEFORE advancing the ratchet: if the DB write fails nothing is consumed and no
                    # ACK is sent, so the sender's retransmission (same chain_index) can be decrypted and stored again
                    self.storage.store_message(
                        msg_id,
                        session.contact_id,
                        "in",
                        packet["timestamp"],
                        plaintext,
                        peer_ip,
                        unreceived=1,
                    )
                except Exception as e:
                    logger.exception(f"Cannot store message {msg_id} from {session.contact_id[:16]}...")
                    self._safe_callback(
                        self.on_statusbar_message,
                        session.contact_id,
                        f"cannot store message, not acknowledged: {e}",
                    )
                    return

            try:
                commit()  # decrypted (and stored, for real messages): NOW advance the ratchet for real
            except ratchet_mod.RatchetError as e:  # cannot happen while the session lock is held; fail closed anyway
                logger.error(f"Ratchet commit refused for {session.contact_id[:16]}...: {e}, killing session")
                session.alive = False
                return

        session.mark_seen(msg_id, dummy=is_dummy)  # only mark seen once actually decrypted

        if not is_dummy:
            # Put in UI the recieval
            self._safe_callback(
                self.on_message, session.contact_id, plaintext, packet["timestamp"]
            )  # already stored+committed: the ACK below must go out anyway

        try:  # send message ACK (dummy messages are ACKed too: indistinguishable from real ones)
            session.send(proto.add_padding(proto.build_message_ack(msg_id, self.identity.fingerprint)))
        except OSError:
            logger.exception(
                "OS error in _handle_incoming_message: "
                "session.send(proto.add_padding(proto.build_message_ack(msg_id, self.identity.fingerprint)))"
            )

    def _dispatch_packet(self, session: Session, packet: dict, peer_ip: str) -> bool:
        """Handle one packet of a session. Returns False when the session must be closed"""
        if packet["type"] == "MESSAGE":  # message, handle with function
            self._handle_incoming_message(session, packet, peer_ip)
        elif packet["type"] == "MESSAGE_ACK":  # ack to message, pop from pending and delete from outbox
            if packet["sender"] != session.peer_fingerprint:  # corrupted or MITM
                return True
            with self.pending_acks_lock:
                entry = self.pending_acks.get(packet["id"])
                if entry is not None and entry["contact_id"] != session.contact_id:
                    return True  # ACK for ANOTHER contact's message: ignore
                if entry is not None:
                    self.pending_acks.pop(packet["id"])
            if entry is None:  # duplicate ACK: still never delete an outbox row that belongs to another contact
                owner = self.storage.outbox_contact(packet["id"])
                if owner is not None and owner != session.contact_id:
                    return True
            is_dummy = entry is not None and entry.get("dummy") is True
            if not is_dummy:
                self._safe_callback(self.on_statusbar_message, session.contact_id, f"ack:{packet['id']}")
            if (
                entry is not None and entry["retries"] == 0
            ):  # Karn: only sample RTT from sends that were never retransmitted (unambiguous timing)
                session.update_rtt(time.time() - entry["sent_at"])
            if not is_dummy:
                self.storage.delete_outbox(packet["id"])
                self._safe_callback(self.on_ack, session.contact_id, packet["id"])
        elif packet["type"] == "CLOSE":  # close session
            return packet["sender"] != session.peer_fingerprint  # corrupted or MITM
        elif packet["type"] == "PRESENCE":  # presence, reply with PRESENCE_ACK
            self._handle_presence(session, packet, reply=True)
        elif packet["type"] == "PRESENCE_ACK":  # presence ack, set online
            self._handle_presence(session, packet, reply=False)
        return True

    def _read_loop(self, session: Session, peer_ip: str):
        """Reading loop for a session"""
        while session.alive and not self._stop.is_set():  # alive session
            try:  # read any packet
                packet, frame_len = proto.read_packet(session.sock, session.wire_key)
            except proto.InvalidPacket:
                break  # drop invalid packet, break reading loop
            except OSError:
                logger.exception("OS error in _read_loop: packet = proto.read_packet(session.sock)")
                break

            if packet is None:  # no packet even without timeout, break loop
                break

            # Rate limit exceeded (bytes/timeframe)
            if not session.rate_limiter.allow(frame_len):
                logger.warning(
                    f"Rate limit exceeded by {session.contact_id[:16]}..., packet type {packet['type']} dropped"
                )
                continue

            try:
                if not self._dispatch_packet(session, packet, peer_ip):
                    break
            except (
                Exception
            ):  # never let the reader thread die silently: leave the loop so the cleanup below always runs
                logger.exception(
                    f"Unexpected error handling a {packet.get('type')} packet from "
                    f"{session.contact_id[:16]}..., closing session"
                )
                break

        # If session isn't alive, end all sessions with peer and set peer as offline
        session.alive = False
        session.destroy()
        with self.sessions_lock:
            removed_current = self.sessions.get(session.contact_id) is session
            if removed_current:
                del self.sessions[session.contact_id]
            replacement = self.sessions.get(session.contact_id)
            superseded = replacement is not None and replacement.alive  # a live newer session replaced this one
        if removed_current or not superseded:  # do not report offline if a live replacement session owns the contact
            self._safe_callback(self.on_status, session.contact_id, "offline")

        try:
            session.sock.close()
        except OSError:
            logger.exception("OS error in _read_loop: session.sock.close()")

    # Send & outbound

    def send_text(self, contact_id: str, text: str, msg_id: str | None = None) -> str:
        """
        Sends text to a peer enqueuing the message in outbox and attempts delivery on a dedicated thread
        If the peer is offline, the message remains pending and will be retried by the background worker.
        """
        if msg_id is None:  # generate new message id if not present
            msg_id = proto.new_message_id()
        self.storage.enqueue_outgoing_message(msg_id, contact_id, proto.now_ms(), text)
        if not self._ghost_active(contact_id):
            threading.Thread(target=self._flush_outbox_for, args=(contact_id,), daemon=True).start()
        return msg_id

    def _get_flush_lock(self, contact_id: str) -> threading.Lock:
        """Get lock to flush outbox"""
        with self._flush_locks_guard:
            lock = self._flush_locks.get(contact_id)
            if lock is None:
                lock = threading.Lock()
                self._flush_locks[contact_id] = lock
            return lock

    def _flush_outbox_for(self, contact_id: str, limit: int | None = None):
        """Flush outbox with an acquired lock (limit=N sends at most N unsent messages)"""
        lock = self._get_flush_lock(contact_id)
        acquired = lock.acquire(timeout=_connect_budget(cv.is_onion_contact_id(contact_id)))
        if not acquired:
            logger.warning(
                f"Flush lock timeout for {contact_id[:16]}...: another flush is still running, "
                "the outbox is retried automatically"
            )
            self._safe_callback(
                self.on_statusbar_message,
                contact_id,
                "Failed to flush outbox, lock is too busy: messages stay queued and are retried automatically",
            )
            return
        try:
            self._flush_outbox_for_locked(contact_id, limit=limit)
        except Exception:
            logger.exception(f"Unexpected error flushing outbox for {contact_id[:16]}...")
        finally:
            lock.release()

    def _flush_outbox_for_locked(self, contact_id: str, limit: int | None = None):
        """Flush outbox for a specific contact (limit=N sends at most N unsent messages)"""
        contact = self.storage.get_contact(contact_id)
        if contact is None:
            self._safe_callback(
                self.on_statusbar_message,
                contact_id,
                "Flushing failed: unknown contact",
            )
            logger.warning(f"Flushing for unknown contact: {contact_id[:16]}...")
            return
        if not self.storage.has_pending(
            contact_id
        ):  # stale flush spawned before clear_chat: do not dial just to send nothing
            return

        try:  # connect first
            session = self._get_or_connect(contact)
        except Exception as e:  # noqa: BLE001 - report any connection failure in the status bar
            self._safe_callback(self.on_statusbar_message, contact[0], f"Failed connection: {e}")
            return

        try:
            pending = self.storage.pending_for(contact_id)
        except Exception:
            logger.exception(f"Failed to read pending messages for {contact_id[:16]}...")
            self._safe_callback(
                self.on_statusbar_message,
                contact_id,
                "Failed to read outbox, messages stay queued and are retried automatically",
            )
            return

        for msg_id, text in pending:  # for every pending message
            # Already sent on this live session: leave any retry to the ACK watchdog, which reuses the original
            # key/chain_index. Checking this also closes the race with a fast ACK that clears pending_acks
            # while the outbox row is not deleted yet (without it the message would be re-encrypted).
            if msg_id in session.sent_msg_ids:
                continue
            with self.pending_acks_lock:
                existing = self.pending_acks.get(msg_id)
            if existing is not None and existing["session"] is session and existing["session"].alive:
                continue

            if (
                len(text.encode("utf-8")) > proto.MAX_MESSAGE_BYTES
            ):  # would not fit one padded packet: refuse BEFORE consuming a ratchet step
                logger.error(f"Outbox message {msg_id} for {contact_id[:16]}... exceeds MAX_MESSAGE_BYTES, dropped")
                self._safe_callback(
                    self.on_statusbar_message,
                    contact_id,
                    "message too long, removed from outbox",
                )
                self.storage.delete_outbox(msg_id)
                continue

            # atomic w.r.t. clear_chat(): either it ran before (message gone, skipped) or it runs after
            # (and discards what is registered here)
            with self._outbox_state_lock:
                if not self.storage.outbox_has(
                    msg_id
                ):  # cleared (or acknowledged) after the outbox was listed: never store/send it
                    continue
                if (
                    self.storage.get_contact(contact_id) is None
                ):  # contact revoked while this flush was running: never resurrect a history row
                    continue

                stored_timestamp = self.storage.get_message_timestamp(msg_id)
                timestamp = stored_timestamp if stored_timestamp is not None else proto.now_ms()
                # persist BEFORE the irreversible steps (ratchet advance + socket write): a DB error leaves everything
                # untouched and retryable
                try:
                    self.storage.store_message(msg_id, contact_id, "out", timestamp, text)
                except Exception as e:
                    logger.exception(f"Cannot store outgoing message {msg_id}")
                    self._safe_callback(
                        self.on_statusbar_message,
                        contact_id,
                        f"Cannot store message, will retry: {e}",
                    )
                    break

                # Get send key
                try:
                    mk, header = session.next_send_key()
                except (
                    ratchet_mod.RatchetError
                ):  # session destroyed under us (peer closed / shutdown): message stays in the outbox
                    session.alive = False
                    break
                # Construct packet
                partial = {
                    "type": "MESSAGE",
                    "id": msg_id,
                    "sender": self.identity.fingerprint,
                    "timestamp": timestamp,
                    "chain_index": header.n,
                    "dh": proto.b64(header.dh),
                    "pn": header.pn,
                }
                aad = proto.message_aad(partial)
                nonce, ct = crypto.encrypt_message(mk, text, aad)
                packet = proto.build_message(
                    msg_id,
                    self.identity.fingerprint,
                    timestamp,
                    nonce,
                    ct,
                    header.n,
                    header.dh,
                    header.pn,
                )
                packet = proto.add_padding(packet)
                session.sent_msg_ids.add(msg_id)  # set before send so no concurrent flush can encrypt it again
                # register BEFORE send(): an ACK that wins the race must find its entry
                # (no orphan, no needless retransmission)
                with self.pending_acks_lock:
                    self.pending_acks[msg_id] = {
                        "contact_id": contact_id,
                        "packet": packet,
                        "sent_at": time.time(),
                        "session": session,
                        "retries": 0,
                    }
            if not self.storage.outbox_has(
                msg_id
            ):  # cleared between our check and the socket write: do not transmit it
                continue
            try:  # try to send packet (outside the lock: socket I/O can block)
                session.send(packet)
            except OSError as e:
                with self.pending_acks_lock:  # not sent after all: nothing to wait an ACK for
                    self.pending_acks.pop(msg_id, None)
                session.sent_msg_ids.discard(msg_id)  # a future session may retry it
                self._safe_callback(
                    self.on_statusbar_message,
                    contact_id,
                    f"OS Error: sending message failed: {e}",
                )
                logger.warning(f"OS Error: sending message to {contact_id[:16]}... failed: {e}")
                self.storage.bump_attempts(msg_id)
                session.alive = False
                break
            if limit is not None:
                limit -= 1
                if limit <= 0:
                    break

    ## ACK watchdog

    def _requeue_unacked(self, msg_id: str, contact_id: str, expected_entry: dict | None = None):
        """To use when the session dies while waiting for an ACK: remove the dead pending_acks entry; the message
        remains in the outbox and will be retried on a new session.

        When expected_entry is given, only remove it if it is still the current pending entry: a newer
        session may already have re-registered the same message id."""
        with self.pending_acks_lock:
            if expected_entry is not None and self.pending_acks.get(msg_id) is not expected_entry:
                return
            popped = self.pending_acks.pop(msg_id, None)
        entry = popped if popped is not None else expected_entry
        if entry is not None and entry.get("dummy") is True:
            return  # cover traffic is never stored in the outbox: nothing to requeue or report
        self._safe_callback(
            self.on_statusbar_message,
            contact_id,
            "connection lost waiting for message ack: message remains in outbox, will be retried on reconnect",
        )

    def _ack_watchdog_tick(self):
        """One scan of pending_acks: resend every message whose ACK is overdue"""
        now = time.time()
        with (
            self.pending_acks_lock
        ):  # define "due" packets as ones without acks sent more than this session's backed-off RTO ago
            due = [
                (mid, entry)
                for mid, entry in self.pending_acks.items()
                if now - entry["sent_at"]
                >= entry["session"].current_rto() * (2 ** min(entry["retries"], RTO_BACKOFF_CAP))
            ]

        for mid, entry in due:  # for every message to send again
            try:  # one bad entry must not starve the others
                session = entry["session"]
                with self.pending_acks_lock:
                    if self.pending_acks.get(mid) is not entry:  # replaced by a newer session after the snapshot
                        continue
                if not session.alive:  # session dies
                    self._requeue_unacked(mid, entry["contact_id"], expected_entry=entry)
                    continue
                with self.pending_acks_lock:  # cleared/dropped/replaced after the snapshot: never retransmit it
                    if self.pending_acks.get(mid) is not entry:
                        continue
                # send SAME EXACT packet (same nonce, same key, same chain_index...) to avoid wasting ratchet
                # steps and possibly misaligning the chains
                try:
                    session.send(entry["packet"])
                    updated = False
                    with self.pending_acks_lock:
                        if (
                            self.pending_acks.get(mid) is entry
                        ):  # edit last sent timestamp and retries only if still current
                            entry["sent_at"] = time.time()
                            entry["retries"] += 1
                            updated = True
                    if updated and not entry.get("dummy"):
                        self._safe_callback(
                            self.on_statusbar_message,
                            entry["contact_id"],
                            f"message not confirmed (rto={session.current_rto():.2f}s), "
                            f"re-sent (try {entry['retries']})",
                        )
                except OSError as e:
                    logger.warning(f"OS Error: retry for message {mid} failed: {e}")
                    session.alive = False
                    self._requeue_unacked(mid, entry["contact_id"], expected_entry=entry)
            except Exception:
                logger.exception(f"ACK watchdog: unexpected error retrying message {mid}, will try again")

    def _retry_outbox_for_live_sessions(self):
        """Safety net: re-flush the outbox of every contact with a live session. A flush can be skipped (lock timeout)
        or miss a message enqueued after it listed the outbox, and nothing else would trigger one until the next
        presence"""
        with self.sessions_lock:
            live = [cid for cid, s in self.sessions.items() if s.alive]
        for cid in live:
            if self._ghost_active(cid):  # Ghost mode delivers pending messages in its own fixed slots
                continue
            if self._get_flush_lock(cid).locked():  # a flush is already running for this contact
                continue
            self._flush_if_online(cid)

    def _ack_watchdog_loop(self):
        """Loop for message ack watchdog. Uses each session's adaptive RTO. Never exits on an error: if it died,
        retransmissions would stop for good"""
        next_outbox_retry = time.time() + OUTBOX_RETRY_INTERVAL
        while not self._stop.is_set():  # if not stopped
            try:
                self._ack_watchdog_tick()
                if time.time() >= next_outbox_retry:
                    next_outbox_retry = time.time() + OUTBOX_RETRY_INTERVAL
                    self._retry_outbox_for_live_sessions()
            except Exception:
                logger.exception("ACK watchdog iteration failed, continuing")
            time.sleep(ACK_WATCHDOG_INTERVAL)  # wait before re-scanning

    def start_ack_watchdog(self):
        """Watchdog for resending non-ACKed messages"""
        t = threading.Thread(target=self._ack_watchdog_loop, daemon=True)
        t.start()
        return t

    def stop(self):
        """Stop all network activity"""
        self._closing.set()
        self._stop.set()
        self.stop_onion()
        if self._listener_sock:  # close sock
            try:
                self._listener_sock.close()
            except OSError:
                logger.exception("OS Error: self._listener_sock.close()")

        with self.sessions_lock:  # kill and destroy all sessions
            for s in self.sessions.values():
                s.alive = False
                s.destroy()
                try:
                    s.sock.shutdown(socket.SHUT_RDWR)  # close() alone does not wake a thread blocked in recv()
                except OSError:
                    pass
                try:
                    s.sock.close()
                except OSError:
                    logger.exception("OS Error: s.sock.close()")
