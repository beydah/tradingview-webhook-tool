"""Durable webhook journal and encrypted exchange configuration."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from cryptography.fernet import Fernet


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
        encrypted = cipher().encrypt(json.dumps(credentials).encode()) if credentials else b""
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


def claim():
    with database() as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT event_id,payload,mode FROM events WHERE status='queued' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if not row:
            return None
        db.execute("UPDATE events SET status='processing' WHERE event_id=?", (row[0],))
        payload = json.loads(row[1])
        mode, credentials = connection(db, payload["exchange"])
        return payload, row[2], mode, credentials


def finish(event_id, status, price=None, error=None, remote_id=None):
    with database() as db, db:
        db.execute(
            "UPDATE events SET status=?,price=?,error=?,remote_id=? WHERE event_id=?",
            (status, price, error, remote_id, event_id),
        )


def dashboard():
    with database() as db:
        events = []
        for row in db.execute(
            "SELECT payload,mode,status,price,error,remote_id FROM events ORDER BY rowid DESC LIMIT 100"
        ):
            payload = json.loads(row[0])
            events.append(payload | dict(zip(("mode", "status", "price", "error", "remote_id"), row[1:])))
        modes = {row[0]: row[1:] for row in db.execute("SELECT exchange,mode,length(credentials) FROM connections")}
    return {"events": events, "connections": [
        {"exchange": exchange, "mode": modes.get(exchange, ("simulation", 0))[0],
         "configured": bool(modes.get(exchange, ("simulation", 0))[1])}
        for exchange in ("binance", "bybit", "okx")
    ]}
