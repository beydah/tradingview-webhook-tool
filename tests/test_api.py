import time

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WEBHOOK_SECRET", "test-webhook")
    monkeypatch.setenv("WEBHOOK_ADMIN_TOKEN", "test-admin")
    monkeypatch.setenv("WEBHOOK_CREDENTIAL_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("WEBHOOK_ENABLE_LIVE", raising=False)
    with TestClient(app) as test_client:
        yield test_client


ADMIN = {"Authorization": "Bearer test-admin"}
SIGNAL = {
    "key": "test-webhook", "event_id": "signal-001", "symbol": "BTC/USDT:USDT",
    "action": "long", "quantity": "0.002", "price": "90000",
}


def test_health_and_dashboard(client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/").status_code == 200
    assert client.get("/static/dashboard.js").status_code == 200
    assert client.get("/api/v1/dashboard").status_code == 401
    status = client.get("/api/v1/dashboard", headers=ADMIN).json()
    assert {e["mode"] for e in status["connections"]} == {"simulation"}


def test_idempotent_webhook_and_simulation_result(client):
    assert client.post("/api/v1/webhook", json=SIGNAL | {"key": "invalid"}).status_code == 403
    response = client.post("/api/v1/webhook", json=SIGNAL)
    assert response.status_code == 202
    assert response.json() == {"event_id": "signal-001", "mode": "simulation", "duplicate": False}
    assert client.post("/api/v1/webhook", json=SIGNAL).json()["duplicate"]
    assert client.post("/api/v1/webhook", json=SIGNAL | {"quantity": "2"}).status_code == 409
    for _ in range(40):
        dashboard = client.get("/api/v1/dashboard", headers=ADMIN).json()
        if dashboard["events"][0]["status"] == "simulated":
            break
        time.sleep(0.05)
    assert len(dashboard["events"]) == 1
    assert dashboard["events"][0]["status"] == "simulated"
    assert dashboard["events"][0]["price"] == "90000"
    assert "test-webhook" not in str(dashboard)


@pytest.mark.parametrize("price", ["NaN", "Infinity", "-Infinity", "0", "-1"])
def test_invalid_prices_and_validation_redaction(client, price):
    response = client.post("/api/v1/webhook", json=SIGNAL | {"price": price, "action": "stop_loss"})
    assert response.status_code == 422
    assert "test-webhook" not in response.text


def test_live_gate_and_encrypted_credentials(client, tmp_path):
    route = "/api/v1/dashboard/connections/okx"
    creds = {"api_key": "test-exchange-key", "api_secret": "test-exchange-secret", "passphrase": "test-passphrase"}
    assert client.put(route, headers=ADMIN, json=creds | {"mode": "live"}).status_code == 403
    assert client.put(route, headers=ADMIN, json=creds | {"mode": "testnet"}).status_code == 200
    assert client.put(route, headers=ADMIN, json={"mode": "testnet"}).status_code == 422
    assert b"test-exchange-secret" not in b"".join(p.read_bytes() for p in tmp_path.glob("webhook.sqlite3*"))
    assert "test-exchange-key" not in client.get("/api/v1/dashboard", headers=ADMIN).text
    response = client.post("/api/v1/dashboard/simulate", headers=ADMIN,
                           json=SIGNAL | {"exchange": "okx"})
    assert response.json()["mode"] == "simulation"


def test_legacy_request_stays_simulated_without_explicit_size(client):
    response = client.post("/webhook", json={
        "key": "test-webhook", "symbol": "BTCUSDT.P", "price": "90000", "alert": "long_open",
    })
    assert response.json()["mode"] == "simulation"
