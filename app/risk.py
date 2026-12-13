"""Perimeter hardening (TradingView IP allowlist, HMAC-SHA256) and Pre-Trade Risk Engine."""

from __future__ import annotations

import hashlib
import hmac
import os
from decimal import Decimal
from typing import Any

# Official TradingView webhook outbound IPv4 addresses.
TRADINGVIEW_WEBHOOK_IPS: frozenset[str] = frozenset(
    {
        "52.89.214.238",
        "34.212.75.30",
        "54.218.53.128",
        "52.32.178.7",
    }
)


def extract_client_ip(client_host: str | None, x_forwarded_for: str | None) -> str:
    """Resolve originating client IP safely (first entry in X-Forwarded-For if present)."""
    if x_forwarded_for:
        first = x_forwarded_for.split(",")[0].strip()
        if first:
            return first
    return (client_host or "").strip()


def is_ip_allowed(client_host: str | None, x_forwarded_for: str | None = None) -> bool:
    """Return True if IP allowlist is disabled or client IP is in TradingView's official set."""
    if os.getenv("WEBHOOK_ALLOW_TV_IPS", "").lower() != "true":
        return True
    ip = extract_client_ip(client_host, x_forwarded_for)
    extra = {x.strip() for x in os.getenv("WEBHOOK_EXTRA_IPS", "").split(",") if x.strip()}
    return ip in (TRADINGVIEW_WEBHOOK_IPS | extra)


def verify_hmac_signature(raw_body: bytes, signature_header: str | None, secret: str | None) -> bool:
    """Verify `X-Webhook-Signature: sha256=<hex>` using constant-time digest comparison."""
    if not secret or not signature_header:
        return False
    provided = signature_header.strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:].strip()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided.lower(), expected.lower())


def check_slippage_bps(expected_price: Decimal, market_price: Decimal, max_slippage_bps: int) -> str | None:
    """Return rejection reason if market price deviates beyond `max_slippage_bps` (1 bps = 0.01%)."""
    if max_slippage_bps <= 0 or expected_price <= 0 or market_price <= 0:
        return None
    diff_bps = abs(market_price - expected_price) / expected_price * Decimal(10000)
    if diff_bps > Decimal(max_slippage_bps):
        return (
            f"Slippage guard triggered: deviation {diff_bps:.1f} bps exceeds "
            f"max {max_slippage_bps} bps (signal={expected_price}, market={market_price})."
        )
    return None


def evaluate_pre_trade(
    payload: dict[str, Any],
    mode: str,
    kill_switch: dict[str, Any],
    policy: dict[str, Any],
    stats: dict[str, Any],
) -> str | None:
    """Evaluate all pre-trade risk rules. Returns a human-readable rejection reason or None if allowed."""
    # 1. Persistent Emergency Kill Switch blocks real execution (testnet/live)
    if kill_switch.get("enabled") and mode != "simulation":
        reason = kill_switch.get("reason") or "Emergency kill switch is active."
        return f"Kill switch active: {reason}"

    # 2. Max daily order cap
    max_daily = int(policy.get("max_daily_orders") or 0)
    if max_daily > 0 and int(stats.get("daily_orders") or 0) >= max_daily:
        return f"Daily order cap reached ({stats['daily_orders']}/{max_daily})."

    # 3. Per-symbol cooldown window (closing/exit orders are always permitted to reduce risk!)
    is_exit = payload.get("action") in {"exit_long", "exit_short", "stop_loss", "take_profit"}
    cooldown = int(policy.get("cooldown_seconds") or 0)
    elapsed = stats.get("seconds_since_last_symbol")
    if not is_exit and cooldown > 0 and elapsed is not None and elapsed < cooldown:
        remaining = max(1, int(cooldown - elapsed))
        return f"Symbol cooldown active for {payload.get('symbol')}: wait {remaining}s."

    # 4. Max single-order notional USD cap (when reference price is present)
    max_notional = float(policy.get("max_notional_usd") or 0.0)
    raw_price = payload.get("price")
    if not is_exit and max_notional > 0 and raw_price is not None:
        notional = Decimal(str(payload["quantity"])) * Decimal(str(raw_price))
        if notional > Decimal(str(max_notional)):
            return (
                f"Max notional cap exceeded: estimated ${notional:,.2f} > "
                f"limit ${max_notional:,.2f}."
            )

    return None
