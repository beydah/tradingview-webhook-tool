"""Pydantic v2 request and configuration schemas for TradingView Webhook Tool."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr, model_validator

Exchange = Literal["binance", "bybit", "okx"]
Action = Literal[
    "buy",
    "sell",
    "long",
    "short",
    "exit_long",
    "exit_short",
    "stop_loss",
    "take_profit",
]
Positive = Annotated[
    Decimal,
    Field(gt=0, max_digits=30, decimal_places=16, allow_inf_nan=False),
]
NonNegativeFloat = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Mode = Literal["simulation", "testnet", "live"]


class Signal(BaseModel):
    exchange: Exchange = "binance"
    symbol: str = Field(min_length=3, max_length=70)
    action: Action
    quantity: Positive
    market_type: Literal["spot", "swap"] | None = None
    order_type: Literal["limit", "market"] = "market"
    price: Positive | None = None
    position_side: Literal["long", "short"] | None = None

    @model_validator(mode="after")
    def check_order(self) -> Signal:
        if self.market_type is None:
            self.market_type = "spot" if self.action in {"buy", "sell"} else "swap"
        conditional = self.action in {"stop_loss", "take_profit"}
        if (self.order_type == "limit" or conditional) and self.price is None:
            raise ValueError("A limit or trigger price is required.")
        if conditional and (self.position_side is None or self.order_type != "market"):
            raise ValueError("A market trigger requires the position side.")
        if self.market_type == "spot" and self.action not in {"buy", "sell"}:
            raise ValueError("Position actions require a perpetual market.")
        return self

    def payload(self, event_id: str) -> dict:
        return self.model_dump(mode="json") | {"event_id": event_id}


class WebhookSignal(Signal):
    event_id: str = Field(min_length=1, max_length=100)
    key: SecretStr

    def payload(self, event_id: str) -> dict:
        data = super().payload(event_id)
        del data["key"]
        return data


class LegacySignal(BaseModel):
    symbol: str = Field(min_length=3, max_length=70)
    alert: Literal["long_open", "long_close", "short_open", "short_close"]
    price: Positive
    key: SecretStr
    event_id: str | None = Field(default=None, min_length=1, max_length=100)
    quantity: Positive | None = None


class Connection(BaseModel):
    mode: Mode
    api_key: SecretStr | None = None
    api_secret: SecretStr | None = None
    passphrase: SecretStr | None = None


class KillSwitchUpdate(BaseModel):
    enabled: bool
    reason: str = Field(default="", max_length=200)


class RiskPolicy(BaseModel):
    max_notional_usd: NonNegativeFloat = 0.0
    cooldown_seconds: int = Field(default=0, ge=0, le=86400)
    max_daily_orders: int = Field(default=0, ge=0, le=100000)
    max_slippage_bps: int = Field(default=0, ge=0, le=5000)
