"use strict";

const byId = (id) => document.getElementById(id);
const storeKey = "tv-dashboard-token";
const exchangeNames = { binance: "Binance", bybit: "Bybit", okx: "OKX" };
const modes = { simulation: "Simulation", testnet: "Testnet / demo", live: "Live" };
const tone = {
  accepted: "success", simulated: "success", filled: "success", submitted: "success",
  pending: "warning", queued: "warning", rejected: "failure", failed: "failure", error: "failure",
  partially_filled: "warning", reconciling: "warning", needs_review: "warning",
  canceled: "failure", expired: "failure",
};
const dashboard = byId("dashboard");
const accessForm = byId("token-form");
const simulationForm = byId("simulation-form");
const connectionForm = byId("connection-form");
const connectionDialog = byId("connection-dialog");
let snapshot = { events: [], connections: [] };
let editing = null;

function readToken() {
  try { return sessionStorage.getItem(storeKey) || ""; }
  catch { return ""; }
}

let token = readToken();
let sessionVersion = 0;
let refreshVersion = 0;
let polling = false;

function storeToken(value) {
  try {
    if (value) sessionStorage.setItem(storeKey, value);
    else sessionStorage.removeItem(storeKey);
  } catch {
    // An in-memory session still works when the browser blocks storage.
  }
}

function message(text, isError = false, box = byId("notice")) {
  box.textContent = text;
  box.classList.toggle("error", isError);
  box.hidden = !text;
}

class RequestError extends Error {
  constructor(status) {
    super(status === 429 ? "Too many requests. Wait briefly and try again." :
      status === 409 ? "This order cannot be checked with the active connection. Review it on the exchange." :
      status === 422 || status === 400 ? "Check the fields and try again." :
      status >= 500 ? "The server could not complete this request." :
      "The request could not be completed.");
    this.status = status;
  }
}

async function api(path, { method = "GET", body } = {}) {
  const version = sessionVersion;
  const headers = { Accept: "application/json", Authorization: `Bearer ${token}` };
  if (body) headers["Content-Type"] = "application/json";
  const result = await fetch(`/api/v1/dashboard${path}`, {
    method, headers, cache: "no-store", credentials: "same-origin", redirect: "error",
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  if (version !== sessionVersion) throw new DOMException("Session changed", "AbortError");
  if (!result.ok) throw new RequestError(result.status);
  return result.status === 204 ? undefined : result.json();
}

function setSignedIn(signedIn) {
  byId("sign-in").hidden = signedIn;
  byId("sign-out").hidden = !signedIn;
  byId("refresh").hidden = !signedIn;
  dashboard.hidden = !signedIn;
  const marker = document.createElement("span");
  byId("access-status").replaceChildren(marker, signedIn ? " Administrator" : " Signed out");
  byId("access-status").classList.toggle("success", signedIn);
}

function signOut(text = "", isError = false) {
  token = "";
  sessionVersion += 1;
  storeToken("");
  snapshot = { events: [], connections: [] };
  render();
  if (connectionDialog.open) connectionDialog.close();
  setSignedIn(false);
  message(text, isError);
  byId("admin-token").focus();
}

function errorMessage(error, box) {
  if (error.name === "AbortError") return;
  if (error.status === 401 || error.status === 403) {
    signOut("Dashboard access was denied. Check your administrator token.", true);
  } else {
    message(error instanceof RequestError ? error.message :
      "The dashboard could not reach the server. Try again.", true, box);
  }
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function pill(text, kind) {
  return element("span", text, kind ? `pill ${kind}` : "pill");
}

function readable(value) {
  return String(value ?? "").replaceAll("_", " ");
}

function renderEvents() {
  const currentMode = byId("event-filter").value;
  const matches = snapshot.events.filter((event) => !currentMode || event.mode === currentMode);
  const rows = matches.map((event) => {
    const row = document.createElement("tr");
    const signal = element("td", "");
    signal.append(element("strong", event.symbol || "—"), element("span", readable(event.action), "signal-action"));
    if (event.event_id) signal.append(element("span", event.event_id, "event-id"));
    if (event.client_order_id) signal.append(element("code", event.client_order_id, "event-id"));
    const status = element("td", "");
    status.append(pill(readable(event.status) || "Unknown", tone[event.status]));
    if (event.error) status.append(element("p", event.error, "event-error"));
    if (event.status === "needs_review" && event.client_order_id) {
      const retry = element("button", "Check exchange", "button secondary");
      retry.type = "button";
      retry.setAttribute("aria-label", `Check exchange for ${event.client_order_id}`);
      retry.addEventListener("click", () => void withButton(retry, async () => {
        await api(`/events/${encodeURIComponent(event.event_id)}/reconcile`, { method: "POST" });
        message("Exchange lookup queued.");
        await refresh();
      }));
      status.append(retry);
    }
    row.append(signal, element("td", exchangeNames[event.exchange] || event.exchange || "—"),
      element("td", modes[event.mode] || event.mode || "—"), status,
      element("td", event.filled ?? "—"), element("td", event.price ?? "—"));
    return row;
  });
  byId("events").replaceChildren(...rows);
  const empty = byId("empty-events");
  empty.hidden = rows.length > 0;
  empty.textContent = currentMode ? "No events in this mode." : "No events yet.";
}

function openConnection(connection) {
  editing = connection.exchange;
  connectionForm.reset();
  connectionForm.elements.mode.value = modes[connection.mode] ? connection.mode : "simulation";
  byId("connection-title").textContent = `${exchangeNames[editing] || editing} connection`;
  message("", false, byId("connection-error"));
  setConnectionFields();
  connectionDialog.showModal();
}

function setConnectionFields() {
  const mode = connectionForm.elements.mode.value;
  const usesCredentials = mode !== "simulation";
  byId("credentials").hidden = !usesCredentials;
  byId("passphrase-field").hidden = editing !== "okx";
  byId("live-confirmation").hidden = mode !== "live";
  connectionForm.elements.confirm_live.required = mode === "live";
  connectionForm.elements.confirm_live.checked = false;
}

function render() {
  const connections = snapshot.connections;
  byId("event-count").textContent = snapshot.events.length;
  byId("connection-count").textContent = connections.filter(({ configured }) => configured).length;
  byId("live-count").textContent = connections.filter(({ configured, mode }) => configured && mode === "live").length;
  byId("connections").replaceChildren(...connections.map((connection) => {
    const item = document.createElement("li");
    const name = element("div", "", "connection-name");
    const title = exchangeNames[connection.exchange] || connection.exchange;
    const mode = modes[connection.mode] || connection.mode || "Unconfigured";
    name.append(element("strong", title), pill(mode, connection.mode === "live" ? "warning" : ""));
    const button = element("button", "Configure", "button secondary");
    button.type = "button";
    button.setAttribute("aria-label", `Configure ${title}`);
    button.addEventListener("click", () => openConnection(connection));
    item.append(name, button);
    return item;
  }));
  renderEvents();
}

async function refresh() {
  const version = ++refreshVersion;
  const data = await api("");
  if (!Array.isArray(data.events) || !Array.isArray(data.connections)) throw new Error("Invalid dashboard response");
  if (version !== refreshVersion) return;
  if (dashboard.hidden || JSON.stringify(data) !== JSON.stringify(snapshot)) {
    snapshot = data;
    render();
    setSignedIn(true);
  }
}

async function withButton(button, action, onError = errorMessage) {
  button.disabled = true;
  try { await action(); }
  catch (error) { onError(error); }
  finally { button.disabled = false; }
}

accessForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const input = byId("admin-token");
  token = input.value.trim();
  sessionVersion += 1;
  input.value = "";
  message("");
  void withButton(event.submitter, async () => {
    await refresh();
    storeToken(token);
    byId("workspace").focus();
  });
});

byId("sign-out").addEventListener("click", () => signOut());
byId("refresh").addEventListener("click", (event) => {
  message("");
  void withButton(event.currentTarget, refresh);
});
byId("event-filter").addEventListener("change", renderEvents);

window.setInterval(async () => {
  if (polling || dashboard.hidden || document.hidden || connectionDialog.open) return;
  polling = true;
  try {
    await refresh();
  } catch (error) {
    if (error.status === 401 || error.status === 403) errorMessage(error);
  } finally {
    polling = false;
  }
}, 5000);

function isTrigger(action) {
  return action === "stop_loss" || action === "take_profit";
}

simulationForm.elements.action.addEventListener("change", () => {
  const trigger = isTrigger(simulationForm.elements.action.value);
  byId("position-side").hidden = !trigger;
  simulationForm.elements.price.required = trigger;
});

simulationForm.addEventListener("submit", (event) => {
  event.preventDefault();
  message("");
  const values = new FormData(simulationForm);
  const body = {
    exchange: values.get("exchange"), action: values.get("action"),
    symbol: String(values.get("symbol")).trim(), quantity: values.get("quantity"),
  };
  if (values.get("price")) body.price = values.get("price");
  if (isTrigger(body.action)) body.position_side = values.get("position_side");
  void withButton(event.submitter, async () => {
    const result = await api("/simulate", { method: "POST", body });
    byId("event-filter").value = "simulation";
    message("Simulation submitted.");
    for (let attempt = 0; attempt < 8; attempt += 1) {
      await refresh();
      if (snapshot.events.some((entry) => entry.event_id === result.event_id && entry.status === "simulated")) break;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  });
});

connectionForm.elements.mode.addEventListener("change", setConnectionFields);
byId("close-connection").addEventListener("click", () => connectionDialog.close());
connectionDialog.addEventListener("close", () => {
  connectionForm.reset();
  editing = null;
});
connectionForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const box = byId("connection-error");
  message("", false, box);
  const values = new FormData(connectionForm);
  const body = { mode: values.get("mode") };
  let saved = false;
  if (body.mode !== "simulation") {
    for (const field of ["api_key", "api_secret", "passphrase"]) {
      if (field === "passphrase" && editing !== "okx") continue;
      if (values.get(field)) body[field] = values.get(field);
      connectionForm.elements[field].value = "";
    }
  }
  const exchange = editing;
  void withButton(event.submitter, async () => {
    await api(`/connections/${encodeURIComponent(exchange)}`, { method: "PUT", body });
    saved = true;
    connectionDialog.close();
    message("Connection saved.");
    await refresh();
  }, (error) => errorMessage(error, saved ? undefined : box));
});

if (token) void refresh().catch(errorMessage);
