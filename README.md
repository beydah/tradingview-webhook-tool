# TradingView Webhook Tool

Receive TradingView alerts, test signals in a browser dashboard, and route supported orders to Binance, Bybit or OKX. A fresh installation runs in simulation. No exchange key is needed to try it.

## Quick start

1. Copy .env.example to .env and set unique values for WEBHOOK_SECRET and WEBHOOK_ADMIN_TOKEN. Use a secret manager or generate each value with python -c "import secrets; print(secrets.token_urlsafe(32))".
2. Run docker compose up --build --wait.
3. Open http://localhost:8080, enter the admin token, and run a sample simulation. The dashboard shows the event, its mode and status.

See [deployment and webhook examples](docs/deployment.md) for Dokploy, supported route types, exchange settings and upgrade notes.

## Project layout

| Path | Purpose |
|---|---|
| app/main.py | API routes, input validation and background worker |
| app/core/event_store.py | SQLite journal, duplicate detection and encrypted credentials |
| app/services/exchange_router.py | Exchange adapter and order validation |
| app/web | Dashboard HTML, CSS and JavaScript |
| tests | HTTP, persistence and adapter tests |
| docs | Deployment and API reference |

Local development uses Python 3.12, pip install -r requirements.txt and python main.py. Run python -m pytest after installing pytest and httpx.

MIT licensed.
