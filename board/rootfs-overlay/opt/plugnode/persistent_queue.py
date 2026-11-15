#!/usr/bin/env python3
"""Member 3: persistent SQLite queue for unsent sensor readings."""
import json, os, sqlite3, threading, time

DB_PATH = os.environ.get("PLUGNODE_DB", "/data/queue.db")
REQUIRE_MOUNT = "PLUGNODE_DB" not in os.environ   # on the Pi, refuse to write unless /data is a real mount
MAX_ROWS = 20000                                  # oldest rows are dropped beyond this
_lock = threading.Lock()
_ready = False


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    return conn


def _init():
    global _ready
    if _ready:
        return
    d = os.path.dirname(DB_PATH)
    if REQUIRE_MOUNT and not os.path.ismount(d):
        raise OSError(f"{d} is not mounted; refusing to write to the root filesystem")
    os.makedirs(d, exist_ok=True)
    try:
        conn = _connect()
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("integrity check failed")
    except sqlite3.DatabaseError:
        os.replace(DB_PATH, f"{DB_PATH}.corrupt-{int(time.time())}")
        conn = _connect()
    conn.execute("CREATE TABLE IF NOT EXISTS readings ("
                 "id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL, ts INTEGER NOT NULL)")
    conn.commit()
    conn.close()
    os.chmod(DB_PATH, 0o600)
    _ready = True


def enqueue_reading(payload):
    """Called by sensor_manager when MQTT publishing fails."""
    try:
        with _lock:
            _init()
            conn = _connect()
            try:
                conn.execute("INSERT INTO readings (payload, ts) VALUES (?, ?)",
                             (json.dumps(payload), int(payload.get("timestamp", time.time()))))
                conn.execute("DELETE FROM readings WHERE id <= (SELECT MAX(id) FROM readings) - ?", (MAX_ROWS,))
                conn.commit()
            finally:
                conn.close()
        return True
    except Exception as e:
        print(f"[Queue:ERROR] enqueue failed: {e}")
        return False


def get_queued_readings(limit=50):
    try:
        with _lock:
            _init()
            conn = _connect()
            try:
                rows = conn.execute("SELECT id, payload FROM readings ORDER BY id LIMIT ?", (limit,)).fetchall()
            finally:
                conn.close()
        return [(i, json.loads(p)) for i, p in rows]
    except Exception as e:
        print(f"[Queue:ERROR] read failed: {e}")
        return []


def remove_queued_readings(ids):
    if not ids:
        return
    try:
        with _lock:
            _init()
            conn = _connect()
            try:
                conn.executemany("DELETE FROM readings WHERE id = ?", [(i,) for i in ids])
                conn.commit()
            finally:
                conn.close()
    except Exception as e:
        print(f"[Queue:ERROR] delete failed: {e}")


def queue_length():
    try:
        with _lock:
            _init()
            conn = _connect()
            try:
                return conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
            finally:
                conn.close()
    except Exception:
        return -1