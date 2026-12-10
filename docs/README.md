# TradingView Webhook Tool

[![CI](https://github.com/beydah/tradingview-webhook-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/beydah/tradingview-webhook-tool/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-397c68)](../LICENSE)

![TradingView Webhook Tool — webhook signals, simulation and exchange routing](assets/overview.svg)

Turn TradingView alerts into trackable order requests. Test a signal in your own dashboard, inspect what happened, and connect Binance, Bybit or OKX when you're ready.

[Quick start](#quick-start) · [Deployment and payloads](deployment.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## See it in action

![Local dashboard demo: select a limit order, run it in simulation and see the result in Event activity](assets/simulation.gif)

The demo uses a synthetic signal and a fresh local database. It runs without exchange credentials.

## Quick start

1. Copy [`.env.example`](../.env.example) to `.env`. Set distinct values for `WEBHOOK_SECRET` and `WEBHOOK_ADMIN_TOKEN`. Run the command below separately for each value.

   ~~~sh
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ~~~

2. Start the app with Docker Compose.

   ~~~sh
   docker compose up --build --wait
   ~~~

3. Open [localhost:8080](http://localhost:8080), enter your admin token and run a sample from **Test a signal**. Inspect the outcome under **Event activity**.

## How orders move through the app

| Step | What happens |
| --- | --- |
| Receive | The webhook validates the payload and queues it in the SQLite journal. The event ID identifies duplicate deliveries. |
| Route | Simulation runs by default. Testnet or live connections must be configured for the target exchange. |
| Track | The dashboard shows order status and reported fills. Review uncertain outcomes before resubmitting an alert. |

See the [deployment reference](deployment.md) for Dokploy, TradingView JSON examples, the supported order types and exchange configuration.

## Local development

Use Python 3.12 and create an isolated virtual environment. Reuse the environment configuration from the quick start.

~~~sh
python -m pip install -r requirements.txt pytest httpx
python -m pytest -q
python main.py
~~~

The [API](../app/main.py) handles webhook ingestion and background processing. The [journal](../app/core/event_store.py) stores events and exchange connections. [Exchange adapters](../app/services/exchange_router.py) validate and route orders. The [dashboard](../app/web/) and [tests](../tests/) run with the same local service.

Released under the [MIT License](../LICENSE).
