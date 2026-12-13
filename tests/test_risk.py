"""Tests for Kill Switch, Pre-Trade Risk Guardrails, Slippage Guard, IP & HMAC helpers."""

from __future__ import annotations

from decimal import Decimal

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import main, risk, store

ADMIN = {"Authorization": "Bearer test-admin"}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WEBHOOK_SECRET", "test-webhook")
    monkeypatch.setenv("WEBHOOK_ADMIN_TOKEN", "test-admin")
    monkeypatch.setenv("WEBHOOK_CREDENTIAL_KEY", Fernet.generate_key().decode())
    store.initialize()
    return tmp_path


def test_kill_switch_blocks_testnet_but_allows_simulation(env):
    store.save_connection("binance", "testnet", {"apiKey": "k", "secret": "s"})
    store.set_kill_switch(True, "FOMC pause")
    sig = main.Signal(action="long", symbol="BTC/USDT:USDT", quantity="0.01", price="90000").payload("ks-1")
    store.submit(sig)
    assert main.process_one()
    ev = store.dashboard()["events"][0]
    assert ev["status"] == "blocked"
    assert "FOMC pause" in ev["error"]

    # Simulation still works for operator testing while kill switch is armed
    sim = main.Signal(action="long", symbol="BTC/USDT:USDT", quantity="0.01", price="90000").payload("ks-sim")
    store.submit(sim, force_simulation=True)
    assert main.process_one()
    assert store.dashboard()["events"][0]["status"] == "simulated"


def test_max_notional_cooldown_and_daily_order_limits(env):
    store.set_risk_policy({"max_notional_usd": 500.0, "cooldown_seconds": 60, "max_daily_orders": 2, "max_slippage_bps": 0})

    # 1. Exceeds max notional ($900 > $500) -> blocked
    big = main.Signal(action="long", symbol="BTC/USDT:USDT", quantity="0.01", price="90000").payload("r-big")
    store.submit(big, force_simulation=True)
    assert main.process_one()
    assert store.dashboard()["events"][0]["status"] == "blocked"
    assert "Max notional" in store.dashboard()["events"][0]["error"]

    # 2. Within notional ($90 <= $500) -> simulated
    ok1 = main.Signal(action="long", symbol="BTC/USDT:USDT", quantity="0.001", price="90000").payload("r-ok1")
    store.submit(ok1, force_simulation=True)
    assert main.process_one()
    assert store.dashboard()["events"][0]["status"] == "simulated"

    # 3. Immediate second entry on same symbol -> blocked by cooldown
    cd = main.Signal(action="long", symbol="BTC/USDT:USDT", quantity="0.001", price="90000").payload("r-cd")
    store.submit(cd, force_simulation=True)
    assert main.process_one()
    assert store.dashboard()["events"][0]["status"] == "blocked"
    assert "cooldown" in store.dashboard()["events"][0]["error"].lower()

    # 4. Exit order on same symbol bypasses cooldown so risk can always be reduced!
    ex = main.Signal(action="exit_long", symbol="BTC/USDT:USDT", quantity="0.001", price="90000").payload("r-exit")
    store.submit(ex, force_simulation=True)
    assert main.process_one()
    assert store.dashboard()["events"][0]["status"] == "simulated"

    # 5. Third order hits daily cap (2/2)
    cap = main.Signal(action="long", symbol="ETH/USDT:USDT", quantity="0.01", price="3000").payload("r-cap")
    store.submit(cap, force_simulation=True)
    assert main.process_one()
    assert store.dashboard()["events"][0]["status"] == "blocked"
    assert "Daily order cap" in store.dashboard()["events"][0]["error"]


def test_slippage_guard_helper_and_risk_api(env):
    assert risk.check_slippage_bps(Decimal("100"), Decimal("100.4"), 50) is None
    err = risk.check_slippage_bps(Decimal("100"), Decimal("101.2"), 50)
    assert err and "Slippage guard" in err

    with TestClient(main.app) as client:
        r1 = client.put("/api/v1/dashboard/kill-switch", headers=ADMIN, json={"enabled": True, "reason": "Audit"})
        assert r1.status_code == 200 and r1.json()["enabled"] is True
        r2 = client.put(
            "/api/v1/dashboard/risk",
            headers=ADMIN,
            json={"max_notional_usd": 2500, "cooldown_seconds": 30, "max_daily_orders": 50, "max_slippage_bps": 40},
        )
        assert r2.status_code == 200 and r2.json()["max_slippage_bps"] == 40
