"""Exchange adapters for explicit market, quantity and trigger handling."""
from decimal import Decimal
import hashlib

import ccxt


def execute(payload, mode, credentials):
    market_type = payload["market_type"]
    exchange_name = payload["exchange"]
    identifier = "binanceusdm" if exchange_name == "binance" and market_type == "swap" else exchange_name
    exchange = getattr(ccxt, identifier)(credentials | {
        "enableRateLimit": True, "timeout": 7000, "options": {"defaultType": market_type},
    })
    if mode == "testnet":
        if exchange_name == "okx":
            exchange.enable_demo_trading(True)
        else:
            exchange.set_sandbox_mode(True)
    exchange.load_markets()
    market = exchange.market(payload["symbol"])
    if not market.get(market_type) or market.get("active") is False:
        raise ValueError("Symbol does not match the selected active market.")
    if market_type == "swap" and not market.get("linear"):
        raise ValueError("Only linear perpetual contracts are supported.")
    action = payload["action"]
    conditional = action in {"stop_loss", "take_profit"}
    closes = action in {"exit_long", "exit_short"} or conditional
    if action not in {"buy", "sell"} and market_type != "swap":
        raise ValueError("Position actions require a linear perpetual market.")
    side = "buy" if action in {"buy", "long", "exit_short"} else "sell"
    if conditional:
        side = "sell" if payload["position_side"] == "long" else "buy"
    quantity = Decimal(payload["quantity"])
    amount = Decimal(exchange.amount_to_precision(market["symbol"], str(quantity)))
    if amount <= 0 or amount != quantity:
        raise ValueError("Quantity must align with the market amount step.")
    order_type = payload["order_type"]
    raw_price = payload.get("price")
    price = None
    if raw_price is not None:
        price = Decimal(exchange.price_to_precision(market["symbol"], raw_price))
        if price <= 0 or price != Decimal(raw_price):
            raise ValueError("Price must align with the market tick size.")
    def check_limit(kind, value):
        limits = market.get("limits", {}).get(kind) or {}
        for key, invalid in (("min", lambda limit: value < limit), ("max", lambda limit: value > limit)):
            limit = limits.get(key)
            if limit is not None and invalid(Decimal(str(limit))):
                raise ValueError(f"{kind.capitalize()} is outside exchange limits.")

    check_limit("amount", amount)
    if price is not None:
        check_limit("price", price)
    reference = price if order_type == "limit" else None
    if reference is None:
        quote = exchange.fetch_ticker(market["symbol"])
        value = quote.get("ask" if side == "buy" else "bid") or quote.get("last")
        if value is None or not Decimal(str(value)).is_finite() or Decimal(str(value)) <= 0:
            raise ValueError("No usable reference price available.")
        reference = Decimal(str(value))
    check_limit("cost", reference * amount * Decimal(str(market.get("contractSize") or 1)))
    client_id = "tv" + hashlib.sha256(payload["event_id"].encode()).hexdigest()[:26]
    params = {"clientOrderId": client_id}
    if exchange_name == "okx":
        params["tdMode"] = "cash" if market_type == "spot" else "cross"
    if closes:
        params["reduceOnly"] = True
    if conditional:
        feature = "stopLossPrice" if action == "stop_loss" else "takeProfitPrice"
        if not exchange.feature_value(market["symbol"], "createOrder", feature):
            raise ValueError("This exchange and market do not advertise the requested trigger order.")
        params[feature] = float(price)
    try:
        if market_type == "spot" and side == "buy" and order_type == "market":
            raise ValueError("Spot market buy sizing is ambiguous. Use a limit buy.")
        return exchange.create_order(
            market["symbol"], order_type, side, float(amount),
            float(price) if order_type == "limit" else None, params,
        )
    except ccxt.NetworkError as error:
        raise UncertainOrder("Exchange response uncertain. Review orders by client ID before re-submitting.") from error


class UncertainOrder(Exception):
    pass
