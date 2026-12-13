# Contributing

Contributions, exchange adapters, and risk guard improvements are welcome.

## Local Setup

```bash
git clone https://github.com/beydah/tradingview-webhook-tool.git
cd tradingview-webhook-tool
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt pytest httpx
pytest -v
```

## Test Suite (`tests/` — 5 files)

- `tests/test_api.py` — Webhook auth, HMAC-SHA256, TradingView IP allowlist, idempotency, encrypted vault
- `tests/test_risk.py` — Kill switch, max notional, cooldown, daily cap, slippage guard
- `tests/test_router.py` — CCXT Binance / Bybit / OKX precision, limits, slippage, timeouts
- `tests/test_order_tracking.py` — Fill tracking, backoff reconciliation, crash recovery
- `tests/test_store.py` — SQLite WAL persistence across restarts

## Guidelines

1. Never commit `.env`, real API keys, or SQLite database files.
2. Keep exchange tests mocked (`unittest.mock.Mock`) so CI runs cleanly offline.
3. Preserve deterministic idempotency and fail-fast `<50ms` webhook ingestion.
