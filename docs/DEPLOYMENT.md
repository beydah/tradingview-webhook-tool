# Deployment & Payloads

## Environment Variables (`.env`)

| Variable | Required | Default | Purpose |
| :--- | :---: | :--- | :--- |
| `WEBHOOK_SECRET` | Yes | — | Shared secret validated in constant time on webhook requests |
| `WEBHOOK_ADMIN_TOKEN` | Yes | — | Bearer token to unlock the operator terminal (`/api/v1/dashboard`) |
| `WEBHOOK_CREDENTIAL_KEY` | For testnet/live | — | Fernet key encrypting exchange API keys at rest in SQLite |
| `WEBHOOK_ENABLE_LIVE` | No | `false` | Must be `true` to allow `live` exchange connections |
| `WEBHOOK_ALLOW_TV_IPS` | No | `false` | Restrict webhooks to TradingView's 4 official outbound IPv4s |
| `WEBHOOK_REQUIRE_HMAC` | No | `false` | Require `X-Webhook-Signature: sha256=<hex>` header on webhooks |
| `RISK_MAX_NOTIONAL_USD` | No | `0` | Default max notional USD per entry order (`0` = disabled) |
| `RISK_COOLDOWN_SECONDS` | No | `0` | Default per-symbol entry cooldown in seconds (`0` = disabled) |
| `RISK_MAX_DAILY_ORDERS` | No | `0` | Default 24-hour rolling order count cap (`0` = disabled) |
| `RISK_MAX_SLIPPAGE_BPS` | No | `0` | Default max live ticker deviation in basis points (`50` = 0.50%) |
| `WEBHOOK_DATA_DIR` | No | `data` | Directory holding `webhook.sqlite3` |

## Docker Compose & Reverse Proxy (HTTPS)

TradingView only delivers webhooks to public **HTTPS port 443** endpoints. Place the container behind **Caddy**, **Nginx**, or **Dokploy**:

```bash
docker compose up -d --build
curl -fsS http://127.0.0.1:8080/health
```

Mount a persistent host volume to `/app/data` so the SQLite WAL journal, encrypted exchange connections, Kill Switch state, and Risk policy survive redeploys.

## Webhook Payloads (`POST /api/v1/webhook`)

### Perpetual Limit Long
```json
{
  "key": "YOUR_WEBHOOK_SECRET",
  "event_id": "{{strategy.order.id}}_{{timenow}}",
  "exchange": "binance",
  "symbol": "BTC/USDT:USDT",
  "action": "long",
  "order_type": "limit",
  "quantity": "0.005",
  "price": "{{close}}"
}
```

### Reduce-Only Stop-Loss Trigger
```json
{
  "key": "YOUR_WEBHOOK_SECRET",
  "event_id": "sl_{{ticker}}_{{timenow}}",
  "exchange": "bybit",
  "symbol": "ETH/USDT:USDT",
  "action": "stop_loss",
  "position_side": "long",
  "order_type": "market",
  "quantity": "0.25",
  "price": "3150"
}
```

### Legacy Endpoint (`POST /webhook`)
Backward-compatible with `{ "key", "symbol": "BTCUSDT.P", "alert": "long_open|long_close|short_open|short_close", "price": "90000" }`. Requests without explicit `event_id` and `quantity` remain safely in `simulation` mode.
