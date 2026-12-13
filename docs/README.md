<div align="center">

<img src="./assets/overview.svg" alt="TradingView Webhook Tool — TradingView Alerts to Binance, Bybit & OKX" width="100%" />

<br />

[![CI](https://img.shields.io/github/actions/workflow/status/beydah/tradingview-webhook-tool/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/beydah/tradingview-webhook-tool/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Venues: Binance · Bybit · OKX](https://img.shields.io/badge/exchanges-Binance%20%C2%B7%20Bybit%20%C2%B7%20OKX-00b894?style=flat-square)](#why-tradingview-webhook-tool)
[![License: MIT](https://img.shields.io/badge/license-MIT-eab308?style=flat-square)](../LICENSE)
[![Release](https://img.shields.io/github/v/release/beydah/tradingview-webhook-tool?style=flat-square)](https://github.com/beydah/tradingview-webhook-tool/releases)

<p>
  <strong>Self-hosted TradingView &amp; Pine Script webhook bridge with a 3Commas-style execution terminal.</strong><br />
  Route alerts to <strong>Binance</strong>, <strong>Bybit</strong>, and <strong>OKX</strong> (Spot &amp; Perpetuals) with idempotent SQLite journaling, a Pre-Trade Risk Engine, persistent Kill Switch, and automated order reconciliation.
</p>

<p>
  <a href="#set-up-with-an-ai-agent">AI Agent Setup</a> &nbsp;·&nbsp;
  <a href="#quickstart">Quickstart</a> &nbsp;·&nbsp;
  <a href="#why-tradingview-webhook-tool">Features</a> &nbsp;·&nbsp;
  <a href="#pine-script-v6-alert-example">Pine v6 Payload</a> &nbsp;·&nbsp;
  <a href="#documentation">Docs</a>
</p>

</div>

---

<div align="center">
  <img src="./assets/simulation.gif" alt="TradingView Webhook Tool — dark execution terminal demo" width="100%" />
  <br />
  <sub><em>Operator terminal running locally in Simulation mode — zero exchange credentials required to test.</em></sub>
</div>

---

## Set up with an AI Agent

Paste this prompt into **Claude Code**, **Codex**, **Cursor**, **Antigravity**, or **OpenBot** to deploy and test safely in Simulation mode:

```text
Inspect https://github.com/beydah/tradingview-webhook-tool and set up a local simulation instance:
1. Clone the repository and copy `.env.example` to `.env`.
2. Generate distinct 32-byte tokens for `WEBHOOK_SECRET`, `WEBHOOK_ADMIN_TOKEN`, and a valid Fernet key for `WEBHOOK_CREDENTIAL_KEY` (keep `WEBHOOK_ENABLE_LIVE=false`).
3. Start the server via `docker compose up --build --wait` (or Python venv + `python main.py`).
4. Verify `/health` returns `status: ok`, run `pytest -v`, and dispatch one synthetic signal to `/api/v1/webhook` to confirm it processes as `simulated`.
```

---

## Quickstart

### Docker Compose (Recommended)

```bash
git clone https://github.com/beydah/tradingview-webhook-tool.git
cd tradingview-webhook-tool
cp .env.example .env
```

Generate three distinct secrets for `.env` (`WEBHOOK_SECRET`, `WEBHOOK_ADMIN_TOKEN`, and `WEBHOOK_CREDENTIAL_KEY`):

```bash
python -c "import secrets; from cryptography.fernet import Fernet; print('WEBHOOK_SECRET=' + secrets.token_urlsafe(32)); print('WEBHOOK_ADMIN_TOKEN=' + secrets.token_urlsafe(32)); print('WEBHOOK_CREDENTIAL_KEY=' + Fernet.generate_key().decode())"
```

Start the bridge and open the operator terminal at **[http://localhost:8080](http://localhost:8080)**:

```bash
docker compose up --build --wait
```

### Local Python (3.12+)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt pytest httpx
pytest -v
python main.py
```

---

## Why `tradingview-webhook-tool`?

| Capability | `tradingview-webhook-tool` | Basic Webhook Scripts | Cloud Signal Relays |
| :--- | :---: | :---: | :---: |
| **Binance + Bybit + OKX** (Spot & Linear Perps via CCXT) | **Yes** | Single exchange | Paid tiers |
| **Fail-fast `<50ms` ingestion** (beats TradingView's 3s timeout) | **Yes** | Blocks on API | Variable |
| **Deterministic Idempotency** (`event_id` → `clientOrderId`) | **Yes** | Double-fill risk | Partial |
| **Pre-Trade Risk Engine** (Notional cap, Cooldown, Daily cap, Slippage) | **Yes** | No | Limited |
| **Persistent Emergency Kill Switch** (survives container restarts) | **Yes** | No | Cloud UI |
| **TradingView IP Allowlist + HMAC-SHA256** + Fernet Vault | **Yes** | Secret string only | Shared keys |
| **Built-in Operator Terminal + Pine v6 Payload Builder** | **Yes** | CLI / logs only | SaaS lock-in |

---

## Pine Script v6 Alert Example

```pinescript
//@version=6
strategy("TV Webhook Strategy", overlay=true)
webhookKey = input.string("YOUR_WEBHOOK_SECRET", "Webhook Secret")

if barstate.isconfirmed
    payload = '{"key":"' + webhookKey + '","event_id":"tv_' + str.tostring(time) + '","exchange":"binance","symbol":"BTC/USDT:USDT","action":"long","order_type":"limit","quantity":"0.005","price":"' + str.tostring(close) + '"}'
    alert(payload, alert.freq_once_per_bar_close)
```

> Or open **Payload & Pine Builder** inside the web terminal to generate and copy exact JSON & Pine v6 templates for any venue and order type (`buy`, `sell`, `long`, `short`, `exit_long`, `exit_short`, `stop_loss`, `take_profit`).

---

## Clean 5-Module Architecture

```text
app/
├── main.py      # FastAPI API, webhook perimeter guard, background execution & reconciliation worker
├── store.py     # SQLite WAL journal, idempotency, Fernet vault, persistent Kill Switch & Risk state
├── risk.py      # TradingView IP allowlist, HMAC-SHA256 verification, Pre-Trade Risk & Slippage Engine
├── router.py    # CCXT multi-exchange adapter (Binance, Bybit, OKX) with precision & limit validation
├── schemas.py   # Strict Pydantic v2 validation & secret redaction
└── web/         # 3Commas-inspired dark operator terminal (Journal, Tester, Pine Builder, Risk, Vault)
```

---

## Documentation

| Document | Purpose |
| :--- | :--- |
| [docs/README.md](./README.md) | Overview, AI agent prompt, quickstart, and Pine v6 example |
| [docs/ARCHITECTURE.md](./ARCHITECTURE.md) | 5-module design, async queue, SQLite WAL state machine, and reconciliation |
| [docs/DEPLOYMENT.md](./DEPLOYMENT.md) | Docker Compose, Dokploy, HTTPS reverse proxy, payloads, and env reference |
| [docs/SECURITY.md](./SECURITY.md) | Perimeter IP allowlist, HMAC-SHA256, Fernet encryption, Kill Switch & risk rules |
| [docs/CONTRIBUTING.md](./CONTRIBUTING.md) | Development workflow, 5-file pytest suite, and exchange adapter guidelines |

---

<div align="center">
  <sub>MIT License · Runs in <strong>Simulation mode</strong> by default — real funds are never touched unless <code>WEBHOOK_ENABLE_LIVE=true</code> and confirmed in the terminal.<br />If this bridge saved you from double-fills or broken webhooks, a ⭐ star helps other algo traders find it.</sub>
</div>
