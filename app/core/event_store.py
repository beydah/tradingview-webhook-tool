"""Durable webhook journal and encrypted exchange configuration."""
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


def database():
    path = Path(os.getenv("WEBHOOK_DATA_DIR", "data")) / "webhook.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return closing(sqlite3.connect(path, timeout=2))


def initialize():
    with database() as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, mode TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', price TEXT, error TEXT,
            remote_id TEXT)""")
        db.execute("BEGIN IMMEDIATE")
        columns = {row[1] for row in db.execute("PRAGMA table_info(events)")}
        for name, kind in (
            ("client_order_id", "TEXT"), ("filled", "TEXT"),
            ("connection_fingerprint", "TEXT"), ("next_check", "REAL"),
            ("check_failures", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in columns:
                db.execute(f"ALTER TABLE events ADD COLUMN {name} {kind}")
        db.execute("CREATE INDEX IF NOT EXISTS events_next_check ON events(next_check) WHERE next_check IS NOT NULL")
        db.execute("""UPDATE events SET status='queued' WHERE status='processing' AND mode='simulation'""")
        db.execute("""UPDATE events SET status='needs_review',
                   error='Original connection identity was not recorded. Check exchange history.'
                   WHERE status IN ('processing','submitted') AND mode!='simulation' AND client_order_id IS NULL""")
        db.execute("""CREATE TABLE IF NOT EXISTS connections (
            exchange TEXT PRIMARY KEY, mode TEXT NOT NULL, credentials BLOB NOT NULL)""")


def connection(db, exchange):
    row = db.execute(
        "SELECT mode, credentials FROM connections WHERE exchange=?", (exchange,)
    ).fetchone()
    return row or ("simulation", b"")


def cipher():
    return Fernet(os.environ["WEBHOOK_CREDENTIAL_KEY"].encode())


def save_connection(exchange, mode, credentials):
    with database() as db, db:
        db.execute("BEGIN IMMEDIATE")
        if any(
            json.loads(row[0])["exchange"] == exchange
            for row in db.execute("SELECT payload FROM events WHERE status IN ('queued','processing')")
        ):
            raise ValueError("Wait for queued and processing events before changing the connection.")
        active_mode, active_credentials = connection(db, exchange)
        if credentials:
            vault = cipher()
            try:
                unchanged = active_mode == mode and active_credentials and (
                    json.loads(vault.decrypt(active_credentials)) == credentials
                )
            except InvalidToken:
                unchanged = False
            encrypted = active_credentials if unchanged else vault.encrypt(json.dumps(credentials).encode())
        else:
            encrypted = b""
        db.execute(
            "INSERT OR REPLACE INTO connections VALUES (?,?,?)", (exchange, mode, encrypted)
        )


def submit(payload, force_simulation=False):
    with database() as db, db:
        db.execute("BEGIN IMMEDIATE")
        mode = "simulation" if force_simulation else connection(db, payload["exchange"])[0]
        encoded = json.dumps(payload, sort_keys=True)
        row = db.execute("SELECT payload, mode FROM events WHERE event_id=?", (payload["event_id"],)).fetchone()
        if row:
            if row[0] != encoded:
                raise ValueError("Event ID already belongs to another signal.")
            return row[1], True
        db.execute(
            "INSERT INTO events(event_id,payload,mode) VALUES (?,?,?)",
            (payload["event_id"], encoded, mode),
        )
        return mode, False


def fingerprint(encrypted):
    return hashlib.sha256(encrypted).hexdigest() if encrypted else None


def claim(client_id_for):
    with database() as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT event_id,payload,mode FROM events WHERE status='queued' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if not row:
            return None
        payload = json.loads(row[1])
        mode, credentials = connection(db, payload["exchange"])
        client_id = client_id_for(row[0]) if row[2] != "simulation" else None
        db.execute(
            """UPDATE events SET status='processing', client_order_id=?, connection_fingerprint=?,
               next_check=? WHERE event_id=?""",
            (client_id, fingerprint(credentials), time.time() + 180 if client_id else None, row[0]),
        )
        return payload, row[2], mode, credentials


def finish(event_id, status, price=None, error=None, remote_id=None, filled=None, delay=None,
           lease=None, failures=0):
    with database() as db, db:
        db.execute(
            """UPDATE events SET status=?, price=COALESCE(?,price), error=?,
               remote_id=COALESCE(?,remote_id), filled=COALESCE(?,filled), next_check=?, check_failures=?
               WHERE event_id=? AND ((? IS NULL AND status='processing') OR next_check=?)""",
            (status, price, error, remote_id, filled, time.time() + delay if delay else None,
             failures, event_id, lease, lease),
        )


def claim_check():
    with database() as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        row = db.execute(
            """SELECT event_id,payload,mode,status,remote_id,client_order_id,connection_fingerprint,check_failures
               FROM events WHERE next_check<=? ORDER BY next_check LIMIT 1""", (now,),
        ).fetchone()
        if row is None:
            return None
        event_id, encoded, mode, status, remote_id, client_id, bound_connection, failures = row
        payload = json.loads(encoded)
        active_mode, encrypted = connection(db, payload["exchange"])
        lease = now + 180
        if status == "processing":
            status = "reconciling"
        db.execute("UPDATE events SET status=?, next_check=? WHERE event_id=?", (status, lease, event_id))
        matching = bound_connection and mode == active_mode and bound_connection == fingerprint(encrypted)
        return payload, mode, status, remote_id, client_id, encrypted if matching else None, failures, lease


def request_check(event_id):
    with database() as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT payload,mode,status,connection_fingerprint FROM events WHERE event_id=?", (event_id,),
        ).fetchone()
        if row is None:
            raise KeyError(event_id)
        payload, mode, status, bound_connection = row
        active_mode, encrypted = connection(db, json.loads(payload)["exchange"])
        if status != "needs_review" or not bound_connection or mode != active_mode or (
            bound_connection != fingerprint(encrypted)
        ):
            raise ValueError("This order cannot be reconciled with the active connection.")
        db.execute(
            "UPDATE events SET status='reconciling', next_check=?, check_failures=0 WHERE event_id=?",
            (time.time(), event_id),
        )


def dashboard():
    with database() as db:
        events = []
        for row in db.execute(
            "SELECT payload,mode,status,price,error,remote_id,filled,client_order_id FROM events ORDER BY rowid DESC LIMIT 100"
        ):
            payload = json.loads(row[0])
            events.append(payload | dict(zip(("mode", "status", "price", "error", "remote_id", "filled", "client_order_id"), row[1:])))
        modes = {row[0]: row[1:] for row in db.execute("SELECT exchange,mode,length(credentials) FROM connections")}
    return {"events": events, "connections": [
        {"exchange": exchange, "mode": modes.get(exchange, ("simulation", 0))[0],
         "configured": bool(modes.get(exchange, ("simulation", 0))[1])}
        for exchange in ("binance", "bybit", "okx")
    ]}
