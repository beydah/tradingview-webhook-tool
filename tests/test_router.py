"""Tests for multi-exchange CCXT router (Binance, Bybit, OKX) and slippage guard."""

from __future__ import annotations

from unittest.mock import Mock

import ccxt
import pytest

from app.router import UncertainOrder, execute, order_exchange


def signal(exchange: str) -> dict:
    return {
        "exchange": exchange,
        "event_id": "test-001",
        "symbol": "BTC/USDT:USDT",
        "market_type": "swap",
        "action": "exit_long",
        "order_type": "limit",
        "quantity": "0.002",
        "price": "90000",
        "position_side": None,
    }


def fake_adapter(monkeypatch, name: str) -> Mock:
    market = {
        "symbol": "BTC/USDT:USDT",
        "swap": True,
        "active": True,
        "linear": True,
        "contractSize": 1,
        "limits": {"amount": {"min": 0.001}, "cost": {"min": 5}},
    }
    exchange = Mock()
    exchange.market.return_value = market
    exchange.amount_to_precision.side_effect = lambda _, value: value
    exchange.price_to_precision.side_effect = lambda _, value: value
    exchange.feature_value.return_value = True
    exchange.fetch_ticker.return_value = {"bid": 90010, "ask": 90020, "last": 90015}
    exchange.create_order.return_value = {"id": "synthetic-001", "status": "open"}
    monkeypatch.setattr(ccxt, name, Mock(return_value=exchange))
    return exchange


@pytest.mark.parametrize(("exchange_name", "adapter"), [("binance", "binanceusdm"), ("bybit", "bybit"), ("okx", "okx")])
def test_routes_reduce_only_in_explicit_test_environment(monkeypatch, exchange_name, adapter):
    exchange = fake_adapter(monkeypatch, adapter)
    assert execute(signal(exchange_name), "testnet", {})["id"] == "synthetic-001"
    assert (exchange.enable_demo_trading if exchange_name in {"binance", "okx"} else exchange.set_sandbox_mode).call_args.args == (True,)
    args = exchange.create_order.call_args.args
    assert args[:5] == ("BTC/USDT:USDT", "limit", "sell", 0.002, 90000.0)
    assert args[5]["reduceOnly"] is True
    assert args[5]["clientOrderId"].startswith("tv")


def test_misaligned_quantity_slippage_and_timeout(monkeypatch):
    exchange = fake_adapter(monkeypatch, "bybit")
    exchange.amount_to_precision.side_effect = None
    exchange.amount_to_precision.return_value = "0.001"
    with pytest.raises(ValueError, match="amount step"):
        execute(signal("bybit"), "testnet", {})
    exchange.create_order.assert_not_called()

    # Slippage breach blocks before order dispatch
    exchange.amount_to_precision.return_value = "0.002"
    exchange.fetch_ticker.return_value = {"bid": 95000, "ask": 95010, "last": 95005}
    with pytest.raises(ValueError, match="Slippage guard"):
        execute(signal("bybit"), "testnet", {}, max_slippage_bps=50)
    exchange.create_order.assert_not_called()

    # Network timeout raises UncertainOrder
    exchange.create_order.side_effect = ccxt.RequestTimeout("synthetic timeout")
    with pytest.raises(UncertainOrder):
        execute(signal("bybit"), "testnet", {})
    exchange.create_order.assert_called_once()


def test_binance_spot_uses_spot_testnet_and_usdm_uses_demo():
    spot = order_exchange(signal("binance") | {"market_type": "spot"}, "testnet", {})
    swaps = order_exchange(signal("binance"), "testnet", {})
    assert "testnet.binance.vision" in spot.urls["api"]["private"]
    assert spot.options["fetchMarkets"]["types"] == ["spot"]
    assert "demo-fapi.binance.com" in swaps.urls["api"]["fapiPrivate"]
    assert swaps.options["fetchMarkets"]["types"] == ["linear"]
