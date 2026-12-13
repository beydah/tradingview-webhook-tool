"""Tests for order fill tracking, reconciliation backoff, crash recovery, and conditional orders."""

from __future__ import annotations

import sqlite3
from unittest.mock import Mock

import ccxt
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import main, router, store

SIGNAL = main.Signal(action="long", symbol="BTC/USDT:USDT", quantity="1").payload("desk/alpha")


@pytest.fixture
def journal(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WEBHOOK_CREDENTIAL_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("WEBHOOK_ADMIN_TOKEN", "test-admin")
    store.initialize()
    store.save_connection("binance", "testnet", {"apiKey": "fake", "secret": "fake"})
    return store


def due(journal):
    with journal.database() as db, db:
        db.execute("UPDATE events SET next_check=1 WHERE next_check IS NOT NULL")


def event(journal):
    return journal.dashboard()["events"][0]


def test_partial_and_full_fills_preserve_order_identity(journal, monkeypatch):
    submit = Mock(return_value={"id": "remote-1", "status": "open"})
    lookup = Mock(
        side_effect=[
            {"id": "remote-1", "status": "open", "filled": 0.25, "average": 125},
            {"id": "remote-1", "status": "closed", "filled": 1, "average": 130},
        ]
    )
    monkeypatch.setattr(main, "execute", submit)
    monkeypatch.setattr(main, "fetch_status", lookup)
    journal.submit(SIGNAL)
    assert main.process_one()
    assert event(journal)["status"] == "submitted"
    assert not main.reconcile_one()
    due(journal)
    assert main.reconcile_one()
    assert event(journal) | {"status": "partially_filled", "filled": "0.25", "price": "125"} == event(journal)
    due(journal)
    assert main.reconcile_one()
    assert event(journal) | {"status": "filled", "filled": "1", "price": "130"} == event(journal)
    due(journal)
    assert not main.reconcile_one()
    assert lookup.call_args.args[-2:] == ("remote-1", router.client_order_id("desk/alpha"))
    submit.assert_called_once()


def test_uncertain_order_is_never_submitted_twice(journal, monkeypatch):
    submit = Mock(side_effect=router.UncertainOrder)
    lookup = Mock(side_effect=ccxt.OrderNotFound)
    monkeypatch.setattr(main, "execute", submit)
    monkeypatch.setattr(main, "fetch_status", lookup)
    journal.submit(SIGNAL)
    assert main.process_one()
    assert event(journal)["status"] == "reconciling"
    for _ in range(5):
        due(journal)
        assert main.reconcile_one()
    assert event(journal)["status"] == "needs_review"
    route = "/api/v1/dashboard/events/desk%2Falpha/reconcile"
    client = TestClient(main.app)
    assert client.post(route).status_code == 401
    assert client.post(route, headers={"Authorization": "Bearer test-admin"}).status_code == 202
    due(journal)
    lookup.side_effect = None
    lookup.return_value = {"id": "remote-2", "status": "closed", "filled": 1, "average": 130}
    assert main.reconcile_one()
    assert event(journal)["status"] == "filled"
    assert lookup.call_args.args[-2:] == (None, router.client_order_id("desk/alpha"))
    assert not main.process_one()
    submit.assert_called_once()


def test_crash_recovery_preserves_original_connection(journal, monkeypatch):
    lookup = Mock()
    monkeypatch.setattr(main, "fetch_status", lookup)
    journal.submit(SIGNAL)
    assert journal.claim(router.client_order_id)
    due(journal)
    lookup.return_value = {"id": "remote-3", "status": "open"}
    assert main.reconcile_one()
    assert event(journal)["status"] == "submitted"
    journal.save_connection("binance", "testnet", {"apiKey": "new", "secret": "new"})
    due(journal)
    assert main.reconcile_one()
    assert event(journal)["status"] == "needs_review"
    lookup.assert_called_once()
    with pytest.raises(ValueError, match="active connection"):
        journal.request_check("desk/alpha")


def test_existing_journal_migrates_without_guessing_exchange_account(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBHOOK_DATA_DIR", str(tmp_path))
    with sqlite3.connect(tmp_path / "webhook.sqlite3") as db:
        db.executescript(
            """
            CREATE TABLE events (event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, mode TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', price TEXT, error TEXT, remote_id TEXT);
            INSERT INTO events VALUES ('old', '{}', 'live', 'submitted', '1', NULL, 'previous');
            """
        )
    store.initialize()
    assert event(store)["status"] == "needs_review"
    assert event(store)["remote_id"] == "previous"
    assert event(store)["price"] == "1"


@pytest.mark.parametrize("venue", ["binance", "bybit", "okx"])
def test_adapter_reads_by_client_id_without_creating_order(venue, monkeypatch):
    exchange = Mock()
    exchange.fetch_open_order.side_effect = ccxt.OrderNotFound
    monkeypatch.setattr(router, "order_exchange", Mock(return_value=exchange))
    payload = SIGNAL | {"exchange": venue}
    router.fetch_status(payload, "testnet", {}, None, "client-id")
    if venue == "bybit":
        exchange.fetch_closed_order.assert_called_once_with(None, payload["symbol"], {"orderLinkId": "client-id"})
    else:
        exchange.fetch_order.assert_called_once_with(None, payload["symbol"], {"clientOrderId": "client-id"})
    exchange.create_order.assert_not_called()


def test_conditional_reads_execution_by_child_id(monkeypatch):
    exchange = Mock()
    exchange.fetch_order.side_effect = [
        {"id": "algo", "info": {"actualOrderId": "order"}},
        {"id": "order", "filled": 0.5, "status": "closed"},
    ]
    monkeypatch.setattr(router, "order_exchange", Mock(return_value=exchange))
    result = router.fetch_status(SIGNAL | {"action": "stop_loss"}, "testnet", {}, None, "client-id")
    assert result == {"id": "algo", "filled": 0.5, "status": "closed"}
    exchange.fetch_order.assert_called_with("order", SIGNAL["symbol"])
