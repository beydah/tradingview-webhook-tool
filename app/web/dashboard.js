(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  const state = {
    token: sessionStorage.getItem("tv_admin_token") || "",
    data: null,
    activeVenue: null,
    pollEnabled: true,
    pollTimer: null,
  };

  const VIEW_TITLES = {
    overview: "Execution overview",
    builder: "TradingView Payload & Pine v6 Builder",
    risk: "Pre-Trade Risk Guardrails & Kill Switch",
    exchanges: "Exchange Connections & Vault",
  };

  function showNotice(msg, isError = false) {
    const el = $("notice");
    if (!msg) { el.hidden = true; return; }
    el.textContent = msg;
    el.className = isError ? "notice error" : "notice";
    el.hidden = false;
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    const res = await fetch(path, { ...opts, headers });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (res.status === 401) signOut("Session expired or invalid token.");
      throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
    }
    return body;
  }

  function signOut(msg = "") {
    state.token = "";
    sessionStorage.removeItem("tv_admin_token");
    clearInterval(state.pollTimer);
    $("dashboard").hidden = true;
    $("sign-in").hidden = false;
    if (msg) {
      $("auth-notice").textContent = msg;
      $("auth-notice").hidden = false;
    } else {
      $("auth-notice").hidden = true;
    }
  }

  function statusPill(status) {
    const map = {
      filled: "pill-green",
      simulated: "pill-teal",
      submitted: "pill-blue",
      partially_filled: "pill-blue",
      queued: "pill-slate",
      processing: "pill-slate",
      reconciling: "pill-amber",
      blocked: "pill-amber",
      needs_review: "pill-amber",
      rejected: "pill-red",
      canceled: "pill-red",
      expired: "pill-red",
    };
    return `<span class="pill ${map[status] || "pill-slate"}">${esc(status.replace("_", " "))}</span>`;
  }

  function modePill(mode) {
    const cls = mode === "live" ? "pill-red" : (mode === "testnet" ? "pill-amber" : "pill-teal");
    return `<span class="pill ${cls}">${esc(mode)}</span>`;
  }

  function renderDashboard(data) {
    state.data = data;
    const events = data.events || [];
    const conns = data.connections || [];
    const ks = data.kill_switch || { enabled: false, reason: "" };
    const risk = data.risk || {};
    const m = data.metrics || {};

    // KPIs
    $("event-count").textContent = String(m.total ?? events.length);
    $("filled-sub").textContent = `${m.filled_or_simulated ?? 0} filled / simulated`;
    $("pending-count").textContent = String(m.pending ?? 0);
    $("review-sub").textContent = `${m.needs_review ?? 0} needs review · ${m.rejected ?? 0} blocked/rejected`;
    const configured = conns.filter((c) => c.configured).length;
    const liveCount = conns.filter((c) => c.mode === "live").length;
    $("connection-count").textContent = `${configured} / ${conns.length}`;
    $("live-sub").textContent = `${liveCount} live · ${conns.filter((c) => c.mode === "testnet").length} testnet`;

    const activeGuards = ["max_notional_usd", "cooldown_seconds", "max_daily_orders", "max_slippage_bps"]
      .filter((k) => Number(risk[k] || 0) > 0).length;
    $("risk-active-count").textContent = `${activeGuards} active`;
    $("risk-sub").textContent = ks.enabled ? "KILL SWITCH ARMED" : "Kill switch disarmed";

    // Topbar & Risk Kill Switch UI
    const ksBtn = $("kill-switch-btn");
    ksBtn.classList.toggle("armed", Boolean(ks.enabled));
    $("kill-switch-label").textContent = ks.enabled ? "KILL SWITCH ON" : "Engine Active";
    $("ks-panel-status").textContent = ks.enabled
      ? `ARMED — ${ks.reason || "Live & testnet execution halted"}`
      : "Disarmed — normal routing";
    $("ks-panel-status").classList.toggle("armed", Boolean(ks.enabled));
    $("ks-toggle-submit").textContent = ks.enabled ? "Disarm Kill Switch (Resume)" : "Arm Emergency Kill Switch";
    $("ks-toggle-submit").className = ks.enabled ? "btn btn-teal full" : "btn btn-danger full";

    // Sync Risk Form inputs if user isn't editing them
    const rf = $("risk-form");
    if (document.activeElement && !rf.contains(document.activeElement)) {
      rf.max_notional_usd.value = risk.max_notional_usd ?? 0;
      rf.cooldown_seconds.value = risk.cooldown_seconds ?? 0;
      rf.max_daily_orders.value = risk.max_daily_orders ?? 0;
      rf.max_slippage_bps.value = risk.max_slippage_bps ?? 0;
    }

    renderEvents();
    renderVenues(conns);
  }

  function renderEvents() {
    if (!state.data) return;
    const modeFilter = $("event-filter").value;
    const statusFilter = $("status-filter").value;
    const q = $("event-search").value.trim().toLowerCase();

    const rows = (state.data.events || []).filter((ev) => {
      if (modeFilter && ev.mode !== modeFilter) return false;
      if (statusFilter && ev.status !== statusFilter) return false;
      if (q && !`${ev.symbol} ${ev.event_id} ${ev.action} ${ev.exchange}`.toLowerCase().includes(q)) return false;
      return true;
    });

    const tbody = $("events");
    tbody.innerHTML = "";
    $("empty-events").hidden = rows.length > 0;

    rows.forEach((ev) => {
      const tr = document.createElement("tr");
      const actionColor = ["buy", "long"].includes(ev.action) ? "color:#22c55e" : (["sell", "short"].includes(ev.action) ? "color:#ef4444" : "color:#a1a1aa");
      tr.innerHTML = `
        <td>
          <div class="sig-main"><span style="${actionColor};text-transform:uppercase">${esc(ev.action)}</span> · ${esc(ev.symbol)}</div>
          <div class="sig-sub">qty ${esc(ev.quantity)} · ${esc(ev.order_type || "market")} · ${esc(ev.event_id.slice(0, 12))}</div>
        </td>
        <td>
          <div class="mono" style="text-transform:uppercase;font-weight:650;margin-bottom:3px">${esc(ev.exchange)}</div>
          ${modePill(ev.mode)}
        </td>
        <td>${statusPill(ev.status)}</td>
        <td class="right num">${esc(ev.filled ?? "—")}</td>
        <td class="right num">${esc(ev.price ?? "—")}</td>
      `;
      tr.addEventListener("click", () => openEventInspector(ev));
      tbody.appendChild(tr);
    });
  }

  function renderVenues(conns) {
    const list = $("connections");
    const grid = $("exchanges-grid");
    list.innerHTML = "";
    grid.innerHTML = "";

    conns.forEach((c) => {
      const li = document.createElement("li");
      li.className = "venue-item";
      li.innerHTML = `
        <div>
          <strong style="text-transform:uppercase">${esc(c.exchange)}</strong>
          <div class="sig-sub">${c.configured ? "Credentials vaulted" : "Simulation only"}</div>
        </div>
        <div style="display:flex;align-items:center;gap:8px">
          ${modePill(c.mode)}
          <button class="mini-btn" type="button">Edit</button>
        </div>
      `;
      li.querySelector("button").addEventListener("click", () => openVenueModal(c));
      list.appendChild(li);

      const card = document.createElement("div");
      card.className = "venue-card";
      card.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center">
          <span class="venue-name">${esc(c.exchange)}</span>
          ${modePill(c.mode)}
        </div>
        <p class="muted">${c.configured ? "Encrypted API keys stored in SQLite vault." : "Running safely in local simulation mode."}</p>
        <button class="btn btn-ghost btn-sm" type="button">Configure ${esc(c.exchange.toUpperCase())}</button>
      `;
      card.querySelector("button").addEventListener("click", () => openVenueModal(c));
      grid.appendChild(card);
    });
  }

  function openEventInspector(ev) {
    const dl = $("event-details");
    const fields = [
      ["Event ID", ev.event_id],
      ["Exchange", `${ev.exchange} (${ev.market_type || "swap"})`],
      ["Signal", `${ev.action} ${ev.quantity} ${ev.symbol} (${ev.order_type || "market"})`],
      ["Mode / Status", `${ev.mode} · ${ev.status}`],
      ["Price / Filled", `${ev.price ?? "—"} / ${ev.filled ?? "—"}`],
      ["Client Order ID", ev.client_order_id ?? "—"],
      ["Remote Order ID", ev.remote_id ?? "—"],
      ["Message / Error", ev.error ?? "None"],
    ];
    dl.innerHTML = fields.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
    const actions = $("event-dialog-actions");
    actions.innerHTML = "";
    if (ev.status === "needs_review") {
      const btn = document.createElement("button");
      btn.className = "btn btn-teal btn-sm";
      btn.textContent = "Reconcile order now";
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/v1/dashboard/events/${encodeURIComponent(ev.event_id)}/reconcile`, { method: "POST" });
          $("event-dialog").close();
          showNotice(`Reconciliation queued for ${ev.event_id}.`);
          refresh();
        } catch (err) {
          showNotice(err.message, true);
        }
      });
      actions.appendChild(btn);
    }
    $("event-dialog").showModal();
  }

  function openVenueModal(conn) {
    state.activeVenue = conn.exchange;
    $("connection-title").textContent = `Configure ${conn.exchange.toUpperCase()}`;
    const form = $("connection-form");
    form.reset();
    form.mode.value = conn.mode;
    $("passphrase-field").hidden = conn.exchange !== "okx";
    $("connection-error").hidden = true;
    syncConnectionModalFields();
    $("connection-dialog").showModal();
  }

  function syncConnectionModalFields() {
    const mode = $("connection-form").mode.value;
    $("credentials").hidden = mode === "simulation";
    $("live-confirmation").hidden = mode !== "live";
  }

  function updatePayloadBuilder() {
    const f = $("builder-form");
    const exchange = f.exchange.value;
    const action = f.action.value;
    const orderType = f.order_type.value;
    const quantity = f.quantity.value.trim() || "0.01";
    const symbol = f.symbol.value.trim() || "BTC/USDT:USDT";
    const needsPrice = orderType === "limit" || action === "stop_loss" || action === "take_profit";

    const payload = {
      key: "YOUR_WEBHOOK_SECRET",
      event_id: "{{strategy.order.id}}_{{timenow}}",
      exchange,
      symbol,
      action,
      order_type: orderType,
      quantity,
    };
    if (needsPrice) payload.price = "{{close}}";
    if (action === "stop_loss" || action === "take_profit") payload.position_side = "long";

    const jsonStr = JSON.stringify(payload, null, 2);
    $("builder-json").textContent = jsonStr;
    $("webhook-url-preview").textContent = `${window.location.origin}/api/v1/webhook`;
    $("builder-pine").textContent =
`//@version=6
strategy("TV Webhook Strategy", overlay=true)
webhookKey = input.string("YOUR_WEBHOOK_SECRET", "Webhook Secret")
if barstate.isconfirmed
    msg = '{"key":"' + webhookKey + '","event_id":"tv_' + str.tostring(time) + '","exchange":"${exchange}","symbol":"${symbol}","action":"${action}","order_type":"${orderType}","quantity":"${quantity}"${needsPrice ? ',"price":"\' + str.tostring(close) + \'"' : ''}}'
    alert(msg, alert.freq_once_per_bar_close)`;
  }

  async function refresh() {
    if (!state.token) return;
    try {
      const data = await api("/api/v1/dashboard");
      renderDashboard(data);
    } catch (err) {
      showNotice(err.message, true);
    }
  }

  function startPolling() {
    clearInterval(state.pollTimer);
    if (state.pollEnabled && state.token) {
      state.pollTimer = setInterval(refresh, 4000);
    }
  }

  // Event listeners
  $("token-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    state.token = $("admin-token").value.trim();
    try {
      const data = await api("/api/v1/dashboard");
      sessionStorage.setItem("tv_admin_token", state.token);
      $("sign-in").hidden = true;
      $("dashboard").hidden = false;
      $("auth-notice").hidden = true;
      renderDashboard(data);
      updatePayloadBuilder();
      startPolling();
    } catch (err) {
      state.token = "";
      $("auth-notice").textContent = err.message;
      $("auth-notice").hidden = false;
    }
  });

  $("sign-out").addEventListener("click", () => signOut());
  $("refresh").addEventListener("click", refresh);

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const view = btn.dataset.view;
      document.querySelectorAll(".nav-item").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", b === btn ? "true" : "false");
      });
      document.querySelectorAll(".view-section").forEach((sec) => {
        sec.hidden = sec.dataset.section !== view;
      });
      $("page-title").textContent = VIEW_TITLES[view] || "Execution overview";
    });
  });

  $("toggle-poll").addEventListener("click", () => {
    state.pollEnabled = !state.pollEnabled;
    $("poll-pulse").classList.toggle("paused", !state.pollEnabled);
    $("poll-label").textContent = state.pollEnabled ? "Auto-sync 4s" : "Paused";
    $("toggle-poll").textContent = state.pollEnabled ? "Pause" : "Resume";
    startPolling();
  });

  ["event-filter", "status-filter", "event-search"].forEach((id) => {
    $(id).addEventListener("input", renderEvents);
    $(id).addEventListener("change", renderEvents);
  });

  const simForm = $("simulation-form");
  simForm.action.addEventListener("change", () => {
    const a = simForm.action.value;
    $("position-side").hidden = !(a === "stop_loss" || a === "take_profit");
  });

  simForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(simForm);
    const body = {
      exchange: fd.get("exchange"),
      action: fd.get("action"),
      symbol: fd.get("symbol"),
      quantity: fd.get("quantity"),
    };
    const price = String(fd.get("price") || "").trim();
    if (price) {
      body.price = price;
      body.order_type = ["stop_loss", "take_profit"].includes(body.action) ? "market" : "limit";
    }
    if (["stop_loss", "take_profit"].includes(body.action)) {
      body.position_side = fd.get("position_side") || "long";
    }
    try {
      const res = await api("/api/v1/dashboard/simulate", { method: "POST", body: JSON.stringify(body) });
      showNotice(`Simulated signal queued (${res.event_id.slice(0, 12)}).`);
      setTimeout(refresh, 450);
    } catch (err) {
      showNotice(err.message, true);
    }
  });

  async function toggleKillSwitch(reasonText) {
    const enabled = !(state.data && state.data.kill_switch && state.data.kill_switch.enabled);
    try {
      await api("/api/v1/dashboard/kill-switch", {
        method: "PUT",
        body: JSON.stringify({ enabled, reason: reasonText || (enabled ? "Operator emergency halt" : "") }),
      });
      showNotice(enabled ? "Emergency Kill Switch ARMED." : "Kill Switch disarmed.");
      refresh();
    } catch (err) {
      showNotice(err.message, true);
    }
  }

  $("kill-switch-btn").addEventListener("click", () => toggleKillSwitch(""));
  $("ks-form").addEventListener("submit", (e) => {
    e.preventDefault();
    toggleKillSwitch($("ks-reason").value.trim());
  });

  $("risk-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = $("risk-form");
    const body = {
      max_notional_usd: Number(f.max_notional_usd.value || 0),
      cooldown_seconds: parseInt(f.cooldown_seconds.value || "0", 10),
      max_daily_orders: parseInt(f.max_daily_orders.value || "0", 10),
      max_slippage_bps: parseInt(f.max_slippage_bps.value || "0", 10),
    };
    try {
      await api("/api/v1/dashboard/risk", { method: "PUT", body: JSON.stringify(body) });
      showNotice("Pre-trade risk guardrails saved.");
      refresh();
    } catch (err) {
      showNotice(err.message, true);
    }
  });

  $("connection-form").mode.addEventListener("change", syncConnectionModalFields);
  $("close-connection").addEventListener("click", () => $("connection-dialog").close());
  $("close-event").addEventListener("click", () => $("event-dialog").close());

  $("connection-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = $("connection-form");
    if (f.mode.value === "live" && !f.confirm_live.checked) {
      $("connection-error").textContent = "Confirm live trading risk checkbox first.";
      $("connection-error").hidden = false;
      return;
    }
    const body = { mode: f.mode.value };
    if (f.mode.value !== "simulation") {
      body.api_key = f.api_key.value;
      body.api_secret = f.api_secret.value;
      if (state.activeVenue === "okx") body.passphrase = f.passphrase.value;
    }
    try {
      await api(`/api/v1/dashboard/connections/${state.activeVenue}`, { method: "PUT", body: JSON.stringify(body) });
      $("connection-dialog").close();
      showNotice(`Saved ${state.activeVenue.toUpperCase()} (${body.mode}) connection.`);
      refresh();
    } catch (err) {
      $("connection-error").textContent = err.message;
      $("connection-error").hidden = false;
    }
  });

  $("builder-form").addEventListener("input", updatePayloadBuilder);
  $("builder-form").addEventListener("change", updatePayloadBuilder);

  async function copyText(text, btn, label) {
    try {
      await navigator.clipboard.writeText(text);
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = label; }, 1400);
    } catch {
      showNotice("Clipboard unavailable in this browser context.", true);
    }
  }
  $("copy-json-btn").addEventListener("click", () => copyText($("builder-json").textContent, $("copy-json-btn"), "Copy JSON"));
  $("copy-pine-btn").addEventListener("click", () => copyText($("builder-pine").textContent, $("copy-pine-btn"), "Copy Pine v6"));

  if (state.token) {
    $("admin-token").value = state.token;
    $("token-form").dispatchEvent(new Event("submit"));
  }
})();
