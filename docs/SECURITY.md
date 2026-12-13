# Security Model

Automating exchange orders exposes real capital. `tradingview-webhook-tool` enforces defense-in-depth by default:

1. **Simulation by default & Explicit Live Gate:** Fresh deployments default every exchange (`binance`, `bybit`, `okx`) to `simulation`. Live routing requires BOTH `WEBHOOK_ENABLE_LIVE=true` on the server AND explicit confirmation in the operator terminal.
2. **Constant-Time Secret & Optional HMAC-SHA256:** Webhook keys and dashboard bearer tokens are checked with `secrets.compare_digest`. Enabling `WEBHOOK_REQUIRE_HMAC=true` enforces `X-Webhook-Signature: sha256=<hmac>` over the raw request body.
3. **TradingView Official IPv4 Allowlist:** Set `WEBHOOK_ALLOW_TV_IPS=true` to accept webhooks strictly from TradingView's official outbound IPs (`52.89.214.238`, `34.212.75.30`, `54.218.53.128`, `52.32.178.7`), reading the first hop of `X-Forwarded-For` behind reverse proxies.
4. **Encrypted Exchange Vault:** API keys, secrets, and OKX passphrases are encrypted at rest with Fernet (`WEBHOOK_CREDENTIAL_KEY`) and never returned in API responses or validation errors.
5. **Persistent Emergency Kill Switch:** Arming the Kill Switch persists to SQLite WAL (`settings` table), surviving container restarts and blocking all `testnet` / `live` routing until explicitly disarmed.
6. **Pre-Trade Risk Guardrails:** Enforces configurable max order notional (USD), per-symbol cooldown (always allowing exit/stop-loss orders so risk can be reduced), 24h order caps, and live ticker slippage tolerance (`max_slippage_bps`).
7. **Deterministic Idempotency:** Every `event_id` maps to a unique `clientOrderId` (`tv<sha256>`). Ambiguous network timeouts trigger reconciliation lookup rather than blind retries — preventing double-fills.

## Reporting a Vulnerability

Please open a private GitHub Security Advisory on `beydah/tradingview-webhook-tool` before public disclosure.
