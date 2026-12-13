"""Tests for durable SQLite WAL store persistence (kill switch, risk policy, schema safety)."""

from __future__ import annotations

from cryptography.fernet import Fernet

from app import store


def test_kill_switch_and_risk_policy_survive_reinitialize(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WEBHOOK_CREDENTIAL_KEY", Fernet.generate_key().decode())
    store.initialize()

    store.set_kill_switch(True, "Restart test")
    store.set_risk_policy({"max_notional_usd": 1500.0, "cooldown_seconds": 45, "max_daily_orders": 20, "max_slippage_bps": 25})

    # Re-initialize simulating container restart
    store.initialize()
    ks = store.get_kill_switch()
    rp = store.get_risk_policy()
    assert ks["enabled"] is True
    assert ks["reason"] == "Restart test"
    assert rp["max_notional_usd"] == 1500.0
    assert rp["cooldown_seconds"] == 45
    assert rp["max_daily_orders"] == 20
    assert rp["max_slippage_bps"] == 25
