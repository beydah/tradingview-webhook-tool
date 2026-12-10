# Deployment and webhook reference

## Dokploy

Create a Compose project from this repository and route HTTPS to port 8080 on the app service. The port published by the Compose file binds to loopback by default. Use the reverse proxy and keep the webhook receiver behind HTTPS. Set WEBHOOK_SECRET and WEBHOOK_ADMIN_TOKEN as distinct secrets. A credential key is needed only for exchange connections. Generate it with python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())". Keep the key backed up separately from the webhook-data volume. Use one replica for this SQLite deployment. Health is available at GET /health.

## TradingView alert

POST application/json to /api/v1/webhook:

~~~json
{
  "event_id": "strategy-15m-BTC-2026-12-10T10:00:00Z-entry",
  "key": "replace-with-webhook-secret",
  "exchange": "binance",
  "symbol": "BTC/USDT:USDT",
  "market_type": "swap",
  "action": "long",
  "order_type": "limit",
  "quantity": "0.002",
  "price": "90000"
}
~~~

Build the event ID from the strategy, market, bar timestamp and signal. Use the same ID for retries of the same signal. An HTTP 202 means the app accepted the event into its durable queue.

The worker polls the exchange for submitted and partially filled orders. The dashboard shows the cumulative filled quantity and the average fill price when the exchange reports them. For ambiguous submissions, the worker looks up the original client order ID. If the exchange cannot confirm an outcome after repeated attempts, the event moves to **Needs review**. Use **Check exchange** to queue another read-only lookup, or check the exchange's order history directly. Confirm the original outcome before resubmitting a signal.

Review open orders recorded before this update directly on the exchange. Those records lack a verified link to the original credentials. Changing credentials or connection mode also ends automatic tracking for orders bound to that connection.

| Market | Actions and limits |
|---|---|
| Spot | buy, sell. Use a limit buy to express base amount and maximum buy price. Market sells use base units. |
| Linear perpetual swap | buy, sell, long, short, exit_long, exit_short. Quantity is in the exchange's contract units. Exit actions are reduce-only. Use one-way position mode. OKX uses cross margin. |
| Stop-loss and take-profit | Use stop_loss or take_profit, a trigger price in price, and long or short in position_side. These are reduce-only market triggers, enabled only where the adapter reports support. |

Markets enforce their own size, precision and cost bounds. A market quote is only used for minimum/maximum cost checks and does not guarantee a fill price.

## Connecting exchanges

| Exchange | Test environment | Live |
|---|---|---|
| Binance | Spot Testnet for spot, USDⓈ-M Futures Demo for swaps | Opt-in |
| Bybit | Testnet credentials | Opt-in |
| OKX | Demo trading credentials with passphrase | Opt-in |

Configure the connection in the dashboard. The dashboard stores one connection per exchange. Binance Spot Testnet and USDⓈ-M Futures Demo use distinct credentials, so select the credentials for the market you intend to test. Live additionally requires WEBHOOK_ENABLE_LIVE=true at deployment level. Keep withdrawal permissions disabled on exchange keys. Local checks use simulated orders and mocked adapter responses. Exchange credentials are required to certify each test environment.

The old /webhook accepts the legacy key, alert, symbol and price. Legacy alerts without an explicit event ID and quantity are recorded in simulation. Review sizing and update your alert before enabling execution. Existing archived trade records are kept in their original database. The new journal uses a separate SQLite file.
