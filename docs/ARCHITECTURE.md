# Architecture

`tradingview-webhook-tool` separates **fast webhook ingestion** from **background exchange execution & order reconciliation** so TradingView never hits its strict 3-second HTTP timeout.

## Execution Pipeline

```text
TradingView Alert (POST /api/v1/webhook)
  │
  ├─► Perimeter Guard (app/risk.py)
  │     • Optional TradingView IPv4 allowlist (X-Forwarded-For aware)
  │     • Constant-time WEBHOOK_SECRET check
  │     • Optional HMAC-SHA256 header verification (X-Webhook-Signature)
  │
  ├─► Durable Enqueue (app/store.py · SQLite WAL)  ──► HTTP 202 Accepted (<50ms)
  │     • Idempotent PRIMARY KEY (event_id) rejects payload mismatches (409)
  │
  └─► Background Worker (app/main.py)
        1. Claim next queued event + bind connection fingerprint + deterministic clientOrderId
        2. Evaluate Persistent Kill Switch & Pre-Trade Risk Guardrails (app/risk.py)
           (max notional USD, per-symbol cooldown, 24h daily cap)
        3. Route via CCXT Adapter (app/router.py)
           • Simulation (default) | Testnet / Demo | Live (gated by WEBHOOK_ENABLE_LIVE=true)
           • Precision, min/max limits, reduceOnly, conditional triggers, live slippage guard
        4. Reconcile ambiguous network timeouts (UncertainOrder) with exponential backoff
```

## 5 Core Modules (`app/`)

| Module | Responsibility |
| :--- | :--- |
| `app/main.py` | FastAPI routes, lifespan worker thread, order state transitions, health & operator APIs |
| `app/store.py` | SQLite WAL schema & migrations, Fernet credential vault, persisted Kill Switch & Risk policy |
| `app/risk.py` | TradingView IP allowlist, HMAC-SHA256 verification, Pre-Trade Risk & Slippage guardrails |
| `app/router.py` | CCXT adapters for Binance (Spot / USD-M), Bybit, and OKX + `fetch_status` lookup |
| `app/schemas.py` | Pydantic v2 models (`Signal`, `WebhookSignal`, `LegacySignal`, `Connection`, `RiskPolicy`, `KillSwitchUpdate`) |

## Order State Machine

`queued` → `processing` → `simulated` | `blocked` (Risk / Kill Switch) | `rejected` (Exchange/Validation) | `submitted` → `partially_filled` → `filled` | `reconciling` → `needs_review` (manual reconcile button in dashboard).
