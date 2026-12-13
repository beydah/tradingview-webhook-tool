"""TradingView Webhook Tool — FastAPI ingestion, risk guard, reconciliation worker, and terminal UI."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import ccxt
import uvicorn
from cryptography.fernet import InvalidToken
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import risk, store
from app.router import UncertainOrder, client_order_id, execute, fetch_status
from app.schemas import Connection, Exchange, KillSwitchUpdate, LegacySignal, RiskPolicy, Signal, WebhookSignal

APP_VERSION = "1.0.0"


def authorized(provided: str, expected: str | None) -> bool:
    return bool(expected) and secrets.compare_digest(provided.encode(), expected.encode())


def admit_admin(authorization: str) -> None:
    token = os.getenv("WEBHOOK_ADMIN_TOKEN")
    if not authorized(authorization, "Bearer " + token if token else ""):
        raise HTTPException(401, "Valid dashboard bearer token required.")


def order_number(value) -> str | None:
    if value is None:
        return None
    number = Decimal(str(value))
    return str(number) if number.is_finite() and number >= 0 else None


def record_order(event_id: str, remote: dict, payload: dict, lease=None) -> None:
    remote_id = remote.get("id")
    filled = order_number(remote.get("filled"))
    average = order_number(remote.get("average"))
    status = remote.get("status")
    if status == "closed":
        conditional = payload["action"] in {"stop_loss", "take_profit"}
        is_trigger_record = conditional and not (filled and Decimal(filled) > 0)
        status = "needs_review" if is_trigger_record else "filled"
        error = (
            "Trigger closed without reported fills. Check the exchange execution history."
            if is_trigger_record
            else None
        )
    elif status in {"canceled", "rejected", "expired"}:
        error = None
    elif lease is None or remote_id:
        status = "partially_filled" if filled and Decimal(filled) > 0 else "submitted"
        error = None
    else:
        raise ccxt.OrderNotFound("The exchange did not supply an order ID or terminal status.")
    store.finish(
        event_id,
        status,
        price=average,
        error=error,
        remote_id=str(remote_id) if remote_id else None,
        filled=filled,
        delay=15 if status in {"submitted", "partially_filled"} else None,
        lease=lease,
    )


def process_one() -> bool:
    item = store.claim(client_order_id)
    if item is None:
        return False
    payload, mode, active_mode, encrypted = item
    event_id = payload["event_id"]

    # Evaluate persistent Kill Switch & Pre-Trade Risk Engine before routing
    policy = store.get_risk_policy()
    kill_state = store.get_kill_switch()
    stats = store.recent_risk_stats(payload["exchange"], payload["symbol"], exclude_event_id=event_id)
    blocked_reason = risk.evaluate_pre_trade(payload, mode, kill_state, policy, stats)
    if blocked_reason:
        store.finish(event_id, "blocked", error=blocked_reason)
        return True

    if mode == "simulation":
        store.finish(event_id, "simulated", payload.get("price"))
        return True

    try:
        if (
            mode != active_mode
            or not encrypted
            or (mode == "live" and os.getenv("WEBHOOK_ENABLE_LIVE") != "true")
        ):
            raise ValueError("Exchange execution mode is unavailable.")
        credentials = json.loads(store.cipher().decrypt(encrypted))
        max_slippage = int(policy.get("max_slippage_bps") or 0)
        remote = execute(payload, mode, credentials, max_slippage_bps=max_slippage) if max_slippage > 0 else execute(payload, mode, credentials)
        record_order(event_id, remote, payload)
    except UncertainOrder:
        store.finish(
            event_id,
            "reconciling",
            error="Exchange response uncertain. Looking up the client order ID.",
            delay=3,
        )
    except ValueError as error:
        store.finish(event_id, "rejected", error=str(error))
    except ccxt.BaseError as error:
        store.finish(event_id, "rejected", error=f"Exchange request failed ({type(error).__name__}).")
    except Exception:
        store.finish(
            event_id,
            "reconciling",
            error="Order outcome could not be confirmed. Looking up the client order ID.",
            delay=3,
        )
    return True


def reconcile_one() -> bool:
    item = store.claim_check()
    if item is None:
        return False
    payload, mode, status, remote_id, client_id, encrypted, failures, lease = item
    event_id = payload["event_id"]
    if not encrypted or not client_id:
        store.finish(event_id, "needs_review", error="The original exchange connection is unavailable.", lease=lease)
        return True
    try:
        credentials = json.loads(store.cipher().decrypt(encrypted))
        remote = fetch_status(payload, mode, credentials, remote_id, client_id)
        record_order(event_id, remote, payload, lease)
    except (ccxt.BaseError, InvalidToken, KeyError, TypeError, ValueError, ArithmeticError):
        failures += 1
        if failures >= 5:
            store.finish(
                event_id,
                "needs_review",
                error="Automatic order lookup ended. Check exchange history.",
                lease=lease,
                failures=failures,
            )
        else:
            store.finish(
                event_id,
                status,
                error="Exchange order lookup will be retried.",
                delay=3 * 2**failures,
                lease=lease,
                failures=failures,
            )
    return True


def worker(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            processed = process_one()
            checked = reconcile_one()
            if not processed and not checked:
                stop.wait(0.35)
        except Exception:
            stop.wait(1)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.initialize()
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=8)


app = FastAPI(title="TradingView Webhook Tool", version=APP_VERSION, lifespan=lifespan)
web = Path(__file__).parent / "web"
app.mount("/static", StaticFiles(directory=web, check_dir=False), name="static")


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, error: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
                for item in error.errors()
            ]
        },
    )


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(web / "index.html")


@app.get("/health")
def health():
    ks = store.get_kill_switch() if Path(os.getenv("WEBHOOK_DATA_DIR", "data"), "webhook.sqlite3").exists() else {"enabled": False}
    return {
        "status": "ok",
        "service": "tradingview-webhook-tool",
        "version": APP_VERSION,
        "kill_switch": bool(ks.get("enabled")),
    }


def _webhook_secret() -> str | None:
    return os.getenv("WEBHOOK_SECRET") or os.getenv("ALERT_KEY")


async def _guard_webhook(request: Request, key_value: str, x_webhook_signature: str | None) -> None:
    if not risk.is_ip_allowed(request.client.host if request.client else None, request.headers.get("x-forwarded-for")):
        raise HTTPException(403, "Source IP is not in the allowed TradingView IP list.")
    secret = _webhook_secret()
    if not authorized(key_value, secret):
        raise HTTPException(403, "Invalid webhook key.")
    require_hmac = os.getenv("WEBHOOK_REQUIRE_HMAC", "").lower() == "true"
    if require_hmac or x_webhook_signature:
        raw_body = await request.body()
        if not risk.verify_hmac_signature(raw_body, x_webhook_signature, secret):
            raise HTTPException(403, "Invalid HMAC-SHA256 webhook signature.")


def enqueue(payload: dict, simulate: bool = False) -> dict:
    try:
        mode, duplicate = store.submit(payload, simulate)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"event_id": payload["event_id"], "mode": mode, "duplicate": duplicate}


@app.post("/api/v1/webhook", status_code=202)
async def webhook(
    signal: WebhookSignal,
    request: Request,
    x_webhook_signature: str | None = Header(default=None),
):
    await _guard_webhook(request, signal.key.get_secret_value(), x_webhook_signature)
    return enqueue(signal.payload(signal.event_id))


@app.post("/webhook")
async def legacy_webhook(
    signal: LegacySignal,
    request: Request,
    x_webhook_signature: str | None = Header(default=None),
):
    await _guard_webhook(request, signal.key.get_secret_value(), x_webhook_signature)
    action = {
        "long_open": "long",
        "short_open": "short",
        "long_close": "exit_long",
        "short_close": "exit_short",
    }[signal.alert]
    event_id = signal.event_id or "legacy-" + hashlib.sha256(
        f"{signal.symbol}:{signal.alert}:{signal.price}:{int(time.time()) // 60}".encode()
    ).hexdigest()
    simulate = signal.event_id is None or signal.quantity is None
    symbol = signal.symbol.removesuffix(".P")
    if "/" not in symbol and symbol.endswith("USDT"):
        symbol = f"{symbol[:-4]}/USDT:USDT"
    payload = Signal(
        symbol=symbol,
        action=action,
        quantity=signal.quantity or Decimal(1),
        price=signal.price,
        market_type="swap",
    ).payload(event_id)
    return {"status": "success"} | enqueue(payload, simulate)


@app.get("/api/v1/dashboard")
def dashboard(authorization: str = Header(default="")):
    admit_admin(authorization)
    return store.dashboard()


@app.post("/api/v1/dashboard/events/{event_id:path}/reconcile", status_code=202)
def reconcile(event_id: str, authorization: str = Header(default="")):
    admit_admin(authorization)
    try:
        store.request_check(event_id)
    except KeyError:
        raise HTTPException(404, "Order event not found.") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"event_id": event_id, "status": "reconciling"}


@app.post("/api/v1/dashboard/simulate", status_code=202)
def simulate(signal: Signal, authorization: str = Header(default="")):
    admit_admin(authorization)
    return enqueue(signal.payload(uuid4().hex), True)


@app.put("/api/v1/dashboard/kill-switch")
def update_kill_switch(body: KillSwitchUpdate, authorization: str = Header(default="")):
    admit_admin(authorization)
    return store.set_kill_switch(body.enabled, body.reason)


@app.put("/api/v1/dashboard/risk")
def update_risk_policy(body: RiskPolicy, authorization: str = Header(default="")):
    admit_admin(authorization)
    return store.set_risk_policy(body.model_dump())


@app.put("/api/v1/dashboard/connections/{exchange}")
def connect(exchange: Exchange, signal: Connection, authorization: str = Header(default="")):
    admit_admin(authorization)
    if signal.mode == "live" and os.getenv("WEBHOOK_ENABLE_LIVE") != "true":
        raise HTTPException(403, "Live mode is disabled at deployment level.")
    credentials: dict[str, str] = {}
    if signal.mode != "simulation":
        if not signal.api_key or not signal.api_secret or (exchange == "okx" and not signal.passphrase):
            raise HTTPException(422, "Provide the exchange key, secret and, for OKX, passphrase.")
        if (
            not signal.api_key.get_secret_value().strip()
            or not signal.api_secret.get_secret_value().strip()
            or (exchange == "okx" and not signal.passphrase.get_secret_value().strip())
        ):
            raise HTTPException(422, "Exchange credentials must not be empty.")
        credentials = {
            "apiKey": signal.api_key.get_secret_value(),
            "secret": signal.api_secret.get_secret_value(),
        }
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


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    uvicorn.run(app, host=os.getenv("WEBHOOK_IP", "127.0.0.1"), port=int(os.getenv("WEBHOOK_PORT", "5001")))


if __name__ == "__main__":
    main()
