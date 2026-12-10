"""TradingView webhook API and the operator dashboard."""
import hashlib
import json
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import ccxt
import uvicorn
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr, model_validator

from app.core import event_store as store
from app.services.exchange_router import UncertainOrder, execute

Exchange = Literal["binance", "bybit", "okx"]
Action = Literal["buy", "sell", "long", "short", "exit_long", "exit_short", "stop_loss", "take_profit"]
Positive = Annotated[Decimal, Field(gt=0, max_digits=30, decimal_places=16, allow_inf_nan=False)]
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
    def check_order(self):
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

    def payload(self, event_id):
        return self.model_dump(mode="json") | {"event_id": event_id}


class WebhookSignal(Signal):
    event_id: str = Field(min_length=1, max_length=100)
    key: SecretStr

    def payload(self, event_id):
        payload = super().payload(event_id)
        del payload["key"]
        return payload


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


def authorized(provided, expected):
    return bool(expected) and secrets.compare_digest(provided.encode(), expected.encode())


def admit_admin(authorization):
    if not authorized(authorization, "Bearer " + token if (token := os.getenv("WEBHOOK_ADMIN_TOKEN")) else ""):
        raise HTTPException(401, "Valid dashboard bearer token required.")


def process_one():
    item = store.claim()
    if item is None:
        return False
    payload, mode, active_mode, encrypted = item
    event_id = payload["event_id"]
    if mode == "simulation":
        store.finish(event_id, "simulated", payload.get("price"))
        return True
    try:
        if mode != active_mode or not encrypted or (
            mode == "live" and os.getenv("WEBHOOK_ENABLE_LIVE") != "true"
        ):
            raise ValueError("Exchange execution mode is unavailable.")
        credentials = json.loads(store.cipher().decrypt(encrypted))
        remote = execute(payload, mode, credentials)
        status = remote.get("status")
        status = {"closed": "filled", "canceled": "canceled", "rejected": "rejected"}.get(status, "submitted")
        store.finish(event_id, status, str(remote["average"]) if remote.get("average") is not None else None,
                     remote_id=remote.get("id"))
    except UncertainOrder:
        store.finish(event_id, "needs_review", error="Exchange response uncertain. Check the exchange order history before retrying.")
    except ValueError as error:
        store.finish(event_id, "rejected", error=str(error))
    except ccxt.BaseError as error:
        store.finish(event_id, "rejected", error=f"Exchange request failed ({type(error).__name__}).")
    except Exception:
        store.finish(event_id, "needs_review", error="Order outcome could not be confirmed. Check the exchange order history.")
    return True


def worker(stop):
    while not stop.is_set():
        try:
            if not process_one():
                stop.wait(0.35)
        except Exception:
            stop.wait(1)


@asynccontextmanager
async def lifespan(_app):
    store.initialize()
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=8)


app = FastAPI(title="TradingView Webhook Tool", version="3.0.0", lifespan=lifespan)
web = Path(__file__).parent / "web"
app.mount("/static", StaticFiles(directory=web, check_dir=False), name="static")


@app.exception_handler(RequestValidationError)
async def invalid_request(_request, error):
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
        for item in error.errors()
    ]})


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(web / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "service": "binance-bot-webhook"}


def require_webhook_key(key):
    if not authorized(key.get_secret_value(), os.getenv("WEBHOOK_SECRET") or os.getenv("ALERT_KEY")):
        raise HTTPException(403, "Invalid webhook key.")


def enqueue(payload, simulate=False):
    try:
        mode, duplicate = store.submit(payload, simulate)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"event_id": payload["event_id"], "mode": mode, "duplicate": duplicate}


@app.post("/api/v1/webhook", status_code=202)
def webhook(signal: WebhookSignal):
    require_webhook_key(signal.key)
    return enqueue(signal.payload(signal.event_id))


@app.post("/webhook")
def legacy_webhook(signal: LegacySignal):
    require_webhook_key(signal.key)
    action = {"long_open": "long", "short_open": "short", "long_close": "exit_long",
              "short_close": "exit_short"}[signal.alert]
    event_id = signal.event_id or "legacy-" + hashlib.sha256(
        f"{signal.symbol}:{signal.alert}:{signal.price}:{int(time.time()) // 60}".encode()
    ).hexdigest()
    if signal.event_id is None or signal.quantity is None:
        simulate = True
    else:
        simulate = False
    symbol = signal.symbol.removesuffix(".P")
    if "/" not in symbol and symbol.endswith("USDT"):
        symbol = f"{symbol[:-4]}/USDT:USDT"
    payload = Signal(symbol=symbol, action=action, quantity=signal.quantity or Decimal(1),
                     price=signal.price, market_type="swap").payload(event_id)
    return {"status": "success"} | enqueue(payload, simulate)


@app.get("/api/v1/dashboard")
def dashboard(authorization: str = Header(default="")):
    admit_admin(authorization)
    return store.dashboard()


@app.post("/api/v1/dashboard/simulate", status_code=202)
def simulate(signal: Signal, authorization: str = Header(default="")):
    admit_admin(authorization)
    return enqueue(signal.payload(uuid4().hex), True)


@app.put("/api/v1/dashboard/connections/{exchange}")
def connect(exchange: Exchange, signal: Connection, authorization: str = Header(default="")):
    admit_admin(authorization)
    if signal.mode == "live" and os.getenv("WEBHOOK_ENABLE_LIVE") != "true":
        raise HTTPException(403, "Live mode is disabled at deployment level.")
    credentials = {}
    if signal.mode != "simulation":
        if not signal.api_key or not signal.api_secret or (exchange == "okx" and not signal.passphrase):
            raise HTTPException(422, "Provide the exchange key, secret and, for OKX, passphrase.")
        if not signal.api_key.get_secret_value().strip() or not signal.api_secret.get_secret_value().strip() or (
            exchange == "okx" and not signal.passphrase.get_secret_value().strip()
        ):
            raise HTTPException(422, "Exchange credentials must not be empty.")
        credentials = {"apiKey": signal.api_key.get_secret_value(), "secret": signal.api_secret.get_secret_value()}
        if signal.passphrase:
            credentials["password"] = signal.passphrase.get_secret_value()
        try:
            store.cipher()
        except (KeyError, ValueError):
            raise HTTPException(503, "Configure a valid credential encryption key on the server.") from None
    try:
        store.save_connection(exchange, signal.mode, credentials)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"exchange": exchange, "mode": signal.mode, "configured": bool(credentials)}


def main():
    from dotenv import load_dotenv

    load_dotenv()
    uvicorn.run(app, host=os.getenv("WEBHOOK_IP", "127.0.0.1"), port=int(os.getenv("WEBHOOK_PORT", "5001")))


if __name__ == "__main__":
    main()
