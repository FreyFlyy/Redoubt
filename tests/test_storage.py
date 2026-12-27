import glob
import json
import os
import threading

import pytest
from sqlcipher3 import dbapi2 as sqlcipher

from redoubt import migration
from redoubt import storage as st

FP1, FP2 = "1" * 64, "2" * 64
SECRET_NAME = "zzz-very-secret-name"
SECRET_TEXT = "zzz-very-secret-text"
SECRET_IP = "203.0.113.77"


@pytest.fixture
def db(tmp_path, vault_key):
    s = st.Storage(vault_key, str(tmp_path / "t.db"))
    yield s
    s.close()


def test_contact_crud(db):
    db.add_contact(FP1, "Bob", "10.0.0.2", 60717, "cHVi")
    assert db.get_contact(FP1) == (FP1, "Bob", "10.0.0.2", 60717, "cHVi")
    assert db.get_contact("f" * 64) is None
    assert db.get_contact_by_ip("10.0.0.2")[0][0] == FP1
    assert db.get_contact_by_ip("10.9.9.9") == []


def test_contacts_sorted_case_insensitive(db):
    db.add_contact(FP1, "bob", "1.1.1.1", 1, "k")
    db.add_contact(FP2, "Alice", "2.2.2.2", 1, "k")
    assert [c[1] for c in db.list_contacts()] == ["Alice", "bob"]


def test_same_ip_returns_all_candidates(db):
    db.add_contact(FP1, "a", "10.0.0.2", 1, "k")
    db.add_contact(FP2, "b", "10.0.0.2", 1, "k")
    assert len(db.get_contact_by_ip("10.0.0.2")) == 2


def test_messages_history_order_and_dedup(db):
    db.store_message("m1", FP1, "in", 100, "first", "10.0.0.2", unreceived=1)
    db.store_message("m2", FP1, "out", 200, "second")
    db.store_message("m2", FP1, "out", 300, "DUPLICATE")  # same id: ignored
    hist = db.get_history(FP1)
    assert [m["text"] for m in hist] == ["first", "second"]
    assert db.message_exists("m1") and not db.message_exists("nope")
    assert db.get_last_message(FP1)["text"] == "second"
    assert db.get_last_message(FP2) is None


def test_history_limit_returns_latest_in_order(db):
    for i in range(10):
        db.store_message(f"m{i}", FP1, "in", i, f"t{i}")
    assert [m["text"] for m in db.get_history(FP1, limit=3)] == ["t7", "t8", "t9"]


def test_unread_counter(db):
    db.store_message("m1", FP1, "in", 1, "a", unreceived=1)
    db.store_message("m2", FP1, "in", 2, "b", unreceived=1)
    db.store_message("m3", FP2, "in", 3, "c", unreceived=1)
    assert db.count_unread_messages(FP1) == 2
    db.mark_messages_as_read(FP1)
    assert db.count_unread_messages(FP1) == 0
    assert db.count_unread_messages(FP2) == 1


def test_outbox_lifecycle(db):
    db.enqueue_outbox("o1", FP1, "hello")
    db.enqueue_outbox(
        "o2", FP1, "world"
    )  # same second as o1: insertion order (rowid) must decide
    assert db.has_pending(FP1) and not db.has_pending(FP2)
    assert db.pending_for(FP1) == [("o1", "hello"), ("o2", "world")]
    assert db.get_pending_ids(FP1) == {"o1", "o2"}
    db.bump_attempts("o1")
    db.delete_outbox("o1")
    assert db.get_pending_ids(FP1) == {"o2"}


def test_outbox_keeps_insertion_order_inside_the_same_second(db):
    for i in range(30):
        db.enqueue_outbox(f"o{i:02d}", FP1, f"t{i}")
    assert [t for _, t in db.pending_for(FP1)] == [f"t{i}" for i in range(30)]


def test_enqueue_outgoing_message_is_atomic_and_idempotent(db):
    db.enqueue_outgoing_message("m1", FP1, 1234, "hello")
    assert db.get_history(FP1) == [
        {
            "id": "m1",
            "direction": "out",
            "timestamp": 1234,
            "text": "hello",
            "peer_ip": None,
        }
    ]
    assert db.get_pending_ids(FP1) == {"m1"}
    assert db.pending_for(FP1) == [("m1", "hello")]

    db.enqueue_outgoing_message(
        "m1", FP1, 9999, "changed on retry"
    )  # same id: both rows untouched
    assert [m["text"] for m in db.get_history(FP1)] == ["hello"]
    assert db.get_history(FP1)[0]["timestamp"] == 1234
    assert db.pending_for(FP1) == [("m1", "hello")]
    row = db.conn.execute("SELECT created_at FROM outbox WHERE id = 'm1'").fetchone()
    assert row[0] == 1234


def test_enqueue_outgoing_message_rolls_back_when_outbox_write_fails(db):
    db.conn.execute(
        "CREATE TRIGGER fail_outbox BEFORE INSERT ON outbox "
        "BEGIN SELECT RAISE(ABORT, 'disk full'); END"
    )
    db.conn.commit()
    with pytest.raises(sqlcipher.IntegrityError):
        db.enqueue_outgoing_message("m1", FP1, 1234, "never delivered")
    assert not db.message_exists("m1")
    assert db.get_history(FP1) == []
    assert not db.outbox_has("m1")
    assert not db.has_pending(FP1)


def test_enqueue_outgoing_message_does_not_ignore_constraint_violations(db):
    with pytest.raises(sqlcipher.IntegrityError):
        db.enqueue_outgoing_message("m1", None, 1234, "bad contact")
    assert not db.message_exists("m1")
    assert not db.outbox_has("m1")

    with pytest.raises(sqlcipher.IntegrityError):
        db.enqueue_outgoing_message("m2", FP1, None, "bad timestamp")
    assert not db.message_exists("m2")
    assert not db.outbox_has("m2")


def test_delete_contact_cascades(db):
    db.add_contact(FP1, "Bob", "1.1.1.1", 1, "k")
    db.store_message("m1", FP1, "in", 1, "x")
    db.enqueue_outbox("o1", FP1, "y")
    db.delete_contact(FP1)
    assert db.get_contact(FP1) is None
    assert db.get_history(FP1) == []
    assert not db.has_pending(FP1)


def test_clear_history_keeps_contact(db):
    db.add_contact(FP1, "Bob", "1.1.1.1", 1, "k")
    db.store_message("m1", FP1, "in", 1, "x")
    db.clear_history(FP1)
    assert db.get_history(FP1) == []
    assert db.get_contact(FP1) is not None


def test_clear_history_also_empties_the_outbox_of_that_contact_only(db):
    db.add_contact(FP1, "Bob", "1.1.1.1", 1, "k")
    db.add_contact(FP2, "Eve", "2.2.2.2", 2, "k")
    db.store_message("m1", FP1, "out", 1, "sent, never acked")
    db.enqueue_outbox("m1", FP1, "sent, never acked")
    db.enqueue_outbox("m2", FP1, "never sent")
    db.enqueue_outbox("m3", FP2, "other contact")
    db.clear_history(FP1)
    assert db.get_history(FP1) == []
    assert not db.has_pending(FP1) and db.pending_for(FP1) == []
    assert not db.outbox_has("m1") and not db.outbox_has("m2")
    assert db.outbox_has("m3") and db.has_pending(FP2)  # other contacts untouched
    assert db.get_contact(FP1) is not None


def test_bare_relative_db_filename_in_current_directory(
    tmp_path, vault_key, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    store = st.Storage(vault_key, "tmp_test.db")
    try:
        store.add_contact(FP1, "Bob", "10.0.0.2", 60717, "cHVi")
        assert store.get_contact(FP1)[1] == "Bob"
    finally:
        store.close()
        for suffix in ("", "-wal", "-shm"):
            path = tmp_path / ("tmp_test.db" + suffix)
            if path.exists():
                path.unlink()


def test_close_is_idempotent_and_later_queries_fail_cleanly(tmp_path, vault_key):
    s = st.Storage(vault_key, str(tmp_path / "c.db"))
    s.close()
    s.close()  # second close: no error
    with pytest.raises(sqlcipher.ProgrammingError):  # a normal exception, not a crash
        s.get_onion_contacts()


_CLOSE_RACE_SCRIPT = """
import os, sys, tempfile, threading
sys.path.insert(0, {root!r})
from redoubt import storage as st
d = tempfile.mkdtemp()
for i in range(150):
    s = st.Storage(bytes(range(32)), os.path.join(d, "t%d.db" % i))
    stop = threading.Event()
    def worker():
        while not stop.is_set():
            try:
                s.get_onion_contacts()
            except Exception:
                return
    ts = [threading.Thread(target=worker, daemon=True) for _ in range(4)]
    [t.start() for t in ts]
    s.close()
    stop.set()
    [t.join() for t in ts]
print("ok")
"""


def test_close_while_other_threads_query_does_not_crash_the_interpreter():
    """Regression: `conn.close()` without the storage lock while a thread was inside a query segfaulted SQLCipher
    (seen as a random crash of the test suite when a handshake thread outlived its test). Runs in a subprocess because
    a failure here is a segmentation fault, which would kill pytest itself."""
    import subprocess
    import sys

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run(
        [sys.executable, "-c", _CLOSE_RACE_SCRIPT.format(root=root)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert r.returncode == 0 and r.stdout.strip() == "ok", (
        f"rc={r.returncode}\n{r.stderr[-800:]}"
    )


def test_pending_for_skips_corrupt_outbox_row_and_returns_healthy_ones(db):
    db.enqueue_outbox("good", FP1, "hello")
    with db._lock:
        db.conn.execute(
            "INSERT INTO outbox (id, contact_fingerprint, message_at_rest, created_at, attempts) "
            "VALUES (?, ?, ?, ?, 0)",
            ("bad", FP1, b"garbage-blob", 1),
        )
        db.conn.commit()
    assert db.pending_for(FP1) == [("good", "hello")]


def test_get_contact_with_missing_json_field_returns_placeholder_without_raising(db):
    blob = migration._vault_encrypt(db.db_key, json.dumps({"name": "No IP"}).encode())
    with db._lock:
        db.conn.execute(
            "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
            (FP1, "1.1.1.1", blob),
        )
        db.conn.commit()
    assert db.get_contact(FP1) == (FP1, "[CONTACT DECRYPT ERROR]", "?", 0, "")
    assert db.list_contacts() == [(FP1, "[CONTACT DECRYPT ERROR]", "?", 0, "")]


def test_storage_default_path_follows_db_file_setting(tmp_path, vault_key, monkeypatch):
    target = tmp_path / "custom" / "redoubt.db"
    monkeypatch.setattr(st, "DB_FILE", str(target))
    store = st.Storage(vault_key)
    try:
        store.add_contact(FP1, "Bob", "10.0.0.2", 60717, "cHVi")
        assert store.get_contact(FP1)[1] == "Bob"
    finally:
        store.close()
    assert target.exists()
    assert not (tmp_path / "redoubt.db").exists()


def test_reopen_with_same_key_and_reject_wrong_key(tmp_path, vault_key):
    path = str(tmp_path / "t.db")
    s = st.Storage(vault_key, path)
    s.add_contact(FP1, "Bob", "1.1.1.1", 1, "k")
    s.close()
    s2 = st.Storage(vault_key, path)
    assert s2.get_contact(FP1)[1] == "Bob"
    s2.close()
    with pytest.raises(ValueError):
        st.Storage(os.urandom(32), path)


def test_no_plaintext_on_disk(tmp_path, vault_key):
    path = str(tmp_path / "t.db")
    s = st.Storage(vault_key, path)
    s.add_contact(FP1, SECRET_NAME, SECRET_IP, 60717, "cHVi")
    s.store_message("m1", FP1, "in", 1, SECRET_TEXT, SECRET_IP)
    s.enqueue_outbox("o1", FP1, SECRET_TEXT)
    s.conn.commit()
    blobs = b""
    for f in glob.glob(path + "*"):  # db + wal + shm
        with open(f, "rb") as fh:
            blobs += fh.read()
    s.close()
    assert b"SQLite format 3" not in blobs[:16]
    assert SECRET_NAME.encode() not in blobs
    assert SECRET_TEXT.encode() not in blobs


def test_history_keeps_insertion_order_inside_the_same_millisecond(db):
    for i in range(30):
        db.store_message(f"m{i:02d}", FP1, "in", 1000, f"t{i}")
    assert [m["text"] for m in db.get_history(FP1)] == [f"t{i}" for i in range(30)]
    assert db.get_last_message(FP1)["text"] == "t29"


def test_concurrent_readers_and_writers_do_not_corrupt_the_shared_connection(db):
    errors, stop = [], threading.Event()

    def writer(n):
        i = 0
        while not stop.is_set():
            try:
                db.store_message(f"w{n}-{i}", FP1, "in", i, "x")
                db.enqueue_outbox(f"o{n}-{i}", FP1, "x")
                db.delete_outbox(f"o{n}-{i}")
            except Exception as e:  # noqa: BLE001 - capture any worker failure for the assertion
                errors.append(e)
            i += 1

    def reader():
        while not stop.is_set():
            try:
                db.get_history(FP1, 50)
                db.count_unread_messages(FP1)
                db.has_pending(FP1)
                db.message_exists("w0-1")
                db.get_last_message(FP1)
                db.list_contacts()
            except Exception as e:  # noqa: BLE001 - capture any worker failure for the assertion
                errors.append(e)

    ts = [threading.Thread(target=writer, args=(n,)) for n in range(2)] + [
        threading.Thread(target=reader) for _ in range(3)
    ]
    for t in ts:
        t.start()
    stop.wait(1.5)
    stop.set()
    for t in ts:
        t.join()
    assert errors == []


def test_migration_reports_records_it_cannot_decrypt(tmp_path, monkeypatch, capsys):
    db_file = str(tmp_path / "redoubt.db")
    monkeypatch.setattr(migration, "_get_db_file", lambda: db_file)
    master, old_key = os.urandom(32), os.urandom(32)
    conn = sqlcipher.connect(db_file, check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    conn.executescript(st.SCHEMA)
    good = migration._vault_encrypt(
        old_key,
        json.dumps(
            {"name": "n", "ip": "1.1.1.1", "port": 1, "public_key_b64": "k"}
        ).encode(),
    )
    conn.execute("INSERT INTO contacts VALUES (?,?,?)", (FP1, "1.1.1.1", good))
    conn.execute(
        "INSERT INTO contacts VALUES (?,?,?)", (FP2, "2.2.2.2", b"garbage" * 10)
    )
    conn.execute(
        "INSERT INTO messages VALUES ('m1',?,'in',1,?,0)", (FP1, b"garbage" * 10)
    )
    conn.commit()

    skipped = migration._migrate_database(conn, old_key, master)

    assert skipped == {"contacts": 1, "messages": 1, "outbox": 0, "secrets": 0}
    err = capsys.readouterr().err
    assert "WARNING" in err and "1 contact(s)" in err and ".pre-migration-backup" in err
    assert os.path.exists(
        db_file + ".pre-migration-backup"
    )  # the untouched original is kept
