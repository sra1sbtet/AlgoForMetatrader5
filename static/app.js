const $ = (selector) => document.querySelector(selector);

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const body = await response.json();
  if (!response.ok) {
    throw new Error(body.message || "Request failed");
  }
  return body;
}

function tradePayload(side) {
  const orderClass = $("#orderClass").value;
  const targetType = $("#orderTargetType").value;
  const payload = {
    symbol: $("#symbol").value.trim(),
    side,
    volume: Number($("#volume").value || 0.01),
    order_class: orderClass,
    target_type: targetType,
  };
  if (orderClass !== "market") {
    payload.price = Number($("#orderPrice").value || 0);
  }
  if (orderClass === "stop_limit") {
    payload.stop_price = Number($("#orderStopPrice").value || 0);
  }
  const slValue = Number($("#orderSl").value || 0);
  if (slValue > 0) {
    payload.sl = slValue;
  }
  if (targetType !== "none") {
    payload.target_value = Number($("#orderTargetValue").value || 0);
  }
  return payload;
}

function strategyPayload() {
  const payload = {
    strategy_type: $("#strategyType").value,
    symbol: $("#stratSymbol").value.trim(),
    timeframe: $("#stratTimeframe").value,
    volume: Number($("#stratVolume").value || 0.01),
    fast_ema: Number($("#fastEma").value || 9),
    slow_ema: Number($("#slowEma").value || 21),
    poll_seconds: Number($("#pollSeconds").value || 10),
    trade_enabled: $("#tradeEnabled").checked,
    stop_loss_type: $("#stopLossType").value,
    stop_loss_value: Number($("#stopLossValue").value || 0),
    take_profit_type: $("#takeProfitType").value,
    take_profit_value: Number($("#takeProfitValue").value || 0),
    money_to_risk_per_trade: Number($("#moneyToRisk").value || 0),
  };
  if (payload.strategy_type === "index_strong_signal") {
    payload.index_name = $("#indexName").value;
    payload.strong_risk_reward = Number($("#strongRiskReward").value || 0);
    payload.minutes_before_market_close_exit = Number($("#exitBeforeClose").value || 0);
    payload.max_trades_per_day = Number($("#maxTradesPerDay").value || 1);
    payload.lockout_after_close_minutes = Number($("#lockoutAfterClose").value || 0);
    payload.exit_after_entry_minutes = Number($("#exitAfterEntry").value || 0);
    payload.lot_increment = Number($("#lotIncrement").value || 0.01);
    payload.minimum_lot = Number($("#minimumLot").value || 0.01);
    payload.maximum_lot = Number($("#maximumLot").value || 0.5);
    payload.cash_per_point_per_lot = Number($("#cashPerPoint").value || 1);
  }
  return payload;
}

function connectPayload() {
  return {
    login: $("#mt5Login").value.trim(),
    password: $("#mt5Password").value,
    server: $("#mt5Server").value.trim(),
  };
}

let latestConnectionStatus = null;
let latestExchangeTime = "";

function timeKey(value) {
  if (!value) return "";
  const raw = String(value).trim();
  if (/^\d+(\.\d+)?$/.test(raw)) {
    const numeric = Number(raw);
    const seconds = numeric > 1_000_000_000_000 ? numeric / 1000 : numeric;
    const date = new Date(seconds * 1000);
    if (!Number.isNaN(date.getTime())) {
      return date.toISOString().replace("T", " ").slice(0, 19);
    }
  }
  return raw.replace("T", " ").replace(/Z$/, "").slice(0, 19);
}

function formatPanelTime(value) {
  return timeKey(value) || "-";
}

function timestampMs(value) {
  if (!value) return Number.NaN;
  const raw = String(value).trim();
  if (/^\d+(\.\d+)?$/.test(raw)) {
    const numeric = Number(raw);
    return numeric > 1_000_000_000_000 ? numeric : numeric * 1000;
  }
  const normalized = raw.includes("T") ? raw : raw.replace(" ", "T");
  const parsed = Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(normalized) ? normalized : `${normalized}Z`);
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

function timeframeMilliseconds(timeframe) {
  const match = String(timeframe || "").trim().toUpperCase().match(/^(M|H|D|W|MN)(\d+)?$/);
  if (!match) return 60_000;
  const amount = Number(match[2] || 1);
  const unit = { M: 60_000, H: 3_600_000, D: 86_400_000, W: 604_800_000, MN: 2_592_000_000 }[match[1]];
  return amount * unit;
}

const EXCHANGE_TIME_ZONE_LABEL = "MT5 Feed";

function exchangeTimeLabel() {
  if (latestExchangeTime) {
    return `${formatPanelTime(latestExchangeTime)} ${EXCHANGE_TIME_ZONE_LABEL}`;
  }
  return `waiting tick | TZ: ${EXCHANGE_TIME_ZONE_LABEL}`;
}

function updateExchangeTimeFromTick(data) {
  const candidate = data?.source_time || data?.time_iso || data?.time;
  if (!candidate) return false;
  latestExchangeTime = candidate;
  renderConnectionText();
  return true;
}

function exchangeTimeSymbol(status, manualSymbol) {
  const strategySymbol = (status?.strategies || []).find((strategy) => strategy?.symbol)?.symbol;
  const strategyInput = $("#stratSymbol");
  return String(strategySymbol || manualSymbol || (strategyInput ? strategyInput.value.trim() : "")).trim();
}

async function refreshExchangeTime(symbol) {
  if (!symbol) return false;
  try {
    const tick = await request(`/api/tick/${encodeURIComponent(symbol)}`);
    return updateExchangeTimeFromTick(tick.data);
  } catch {
    renderConnectionText();
    return false;
  }
}

function renderConnectionText() {
  const mt5 = latestConnectionStatus?.mt5;
  const account = mt5?.account;
  if (!mt5?.connected) {
    $("#connectionText").textContent = "MT5 offline";
    return;
  }
  const accountText = account ? ` | ${account.login} | ${account.server}` : "";
  $("#connectionText").textContent = `MT5 online${accountText} | Exchange Time: ${exchangeTimeLabel()}`;
}

function setConnection(status) {
  latestConnectionStatus = status;
  if (!status?.mt5?.connected) latestExchangeTime = "";
  renderConnectionText();
}

function renderTick(data, options = {}) {
  if (!data) return;
  updateExchangeTimeFromTick(data);
  if (options.updateQuotes === false) return;
  $("#bid").textContent = Number(data.bid || 0).toFixed(5);
  $("#ask").textContent = Number(data.ask || 0).toFixed(5);
  $("#spread").textContent = Number((data.ask || 0) - (data.bid || 0)).toFixed(5);
}

function renderPositions(positions) {
  const body = $("#positionsBody");
  body.innerHTML = "";
  $("#positionsCount").textContent = String((positions || []).length);
  if (!positions || positions.length === 0) {
    body.innerHTML = '<tr><td colspan="10">No live positions</td></tr>';
    return;
  }

  for (const position of positions) {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${position.ticket}</td>
      <td>${position.symbol}</td>
      <td>${position.type === 0 ? "BUY" : "SELL"}</td>
      <td>${position.volume}</td>
      <td>${Number(position.price_open || 0).toFixed(5)}</td>
      <td>${Number(position.price_current || 0).toFixed(5)}</td>
      <td>${position.sl ? Number(position.sl).toFixed(5) : "-"}</td>
      <td>${position.tp ? Number(position.tp).toFixed(5) : "-"}</td>
      <td>${Number(position.profit || 0).toFixed(2)}</td>
      <td><button class="secondary" data-close="${position.ticket}">Close</button></td>
    `;
    body.appendChild(row);
  }
}

const ORDER_TYPE_LABELS = {
  0: "BUY",
  1: "SELL",
  2: "BUY LIMIT",
  3: "SELL LIMIT",
  4: "BUY STOP",
  5: "SELL STOP",
  6: "BUY STOP LIMIT",
  7: "SELL STOP LIMIT",
  8: "CLOSE BY",
};

function renderPendingOrders(orders) {
  const body = $("#pendingOrdersBody");
  if (!body) return;
  body.innerHTML = "";
  $("#pendingOrdersCount").textContent = String((orders || []).length);
  if (!orders || orders.length === 0) {
    body.innerHTML = '<tr><td colspan="9">No pending orders</td></tr>';
    return;
  }

  for (const order of orders) {
    const row = document.createElement("tr");
    const setupTime = formatPanelTime(order.time_setup);
    row.innerHTML = `
      <td>${order.ticket}</td>
      <td>${order.symbol}</td>
      <td>${ORDER_TYPE_LABELS[order.type] ?? order.type}</td>
      <td>${order.volume_current ?? order.volume_initial ?? "-"}</td>
      <td>${order.price_open !== undefined ? Number(order.price_open).toFixed(5) : "-"}</td>
      <td>${order.sl ? Number(order.sl).toFixed(5) : "-"}</td>
      <td>${order.tp ? Number(order.tp).toFixed(5) : "-"}</td>
      <td>${setupTime}</td>
      <td><button class="secondary" data-cancel-order="${order.ticket}">Cancel</button></td>
    `;
    body.appendChild(row);
  }
}

function renderSignals(signals) {
  latestSignals = signals || [];
  const body = $("#signalsBody");
  body.innerHTML = "";
  $("#signalsCount").textContent = String((signals || []).length);
  if (!signals || signals.length === 0) {
    body.innerHTML = '<tr><td colspan="5">No saved signals</td></tr>';
    return;
  }

  for (const item of signals.slice(0, 20)) {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${formatPanelTime(item.source_time || item.candle_time || item.signal_time)}</td>
      <td>${item.symbol}</td>
      <td>${item.timeframe}</td>
      <td>${item.signal}</td>
      <td>${item.price === null ? "-" : Number(item.price).toFixed(5)}</td>
    `;
    body.appendChild(row);
  }
}

function renderOrderHistory(orders) {
  const body = $("#ordersBody");
  body.innerHTML = "";
  $("#ordersCount").textContent = String((orders || []).length);
  if (!orders || orders.length === 0) {
    body.innerHTML = '<tr><td colspan="6">No MT5 orders in the selected history period</td></tr>';
    return;
  }

  for (const item of orders.slice(0, 30)) {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${formatPanelTime(item.source_time || item.order_time)}</td>
      <td>${item.symbol}</td>
      <td>${item.order_type}</td>
      <td>${Number(item.volume || 0).toFixed(2)}</td>
      <td>${item.ticket || "-"}</td>
      <td>${item.status || item.comment || "-"}</td>
    `;
    body.appendChild(row);
  }
}

function strategyRowId(key) {
  return `strategy-${key.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
}

function riskSummary(setting, label) {
  if (!setting || setting.type === "none") return null;
  if (setting.type === "fixed") return `${label} fixed ${setting.value}`;
  if (setting.type === "percent") return `${label} ${setting.value}%`;
  if (setting.type === "psar") return `${label} PSAR`;
  if (setting.type === "risk_reward") return `${label} R:R ${setting.value}:1`;
  return null;
}

function configToStartPayload(config) {
  return {
    strategy_type: config.strategy_type || "ema_crossover",
    index_name: config.index_name,
    symbol: config.symbol,
    timeframe: config.timeframe,
    volume: config.volume,
    fast_ema: config.fast_ema,
    slow_ema: config.slow_ema,
    poll_seconds: config.poll_seconds,
    trade_enabled: config.trade_enabled,
    stop_loss_type: config.stop_loss ? config.stop_loss.type : "none",
    stop_loss_value: config.stop_loss ? config.stop_loss.value : 0,
    take_profit_type: config.take_profit ? config.take_profit.type : "none",
    take_profit_value: config.take_profit ? config.take_profit.value : 0,
    money_to_risk_per_trade: config.money_to_risk_per_trade ?? config.risk?.money_to_risk_per_trade ?? 15,
    strong_risk_reward: config.risk?.strong_risk_reward_add,
    minutes_before_market_close_exit: config.risk?.minutes_before_market_close_exit,
    max_trades_per_day: config.risk?.max_trades_per_day,
    lockout_after_close_minutes: config.risk?.lockout_after_close_minutes,
    exit_after_entry_minutes: config.risk?.exit_after_entry_minutes,
    quantity_config: config.quantity_config,
    exchange: config.exchange,
    session_name: config.session_name,
    session_enabled: config.session_enabled,
    session_start: config.session_start,
    session_end: config.session_end,
    session_timezone: config.session_timezone || config.session?.timezone || "MT5",
    weekdays_only: config.weekdays_only,
  };
}

let latestStrategiesByKey = {};
let editingStrategyKey = null;
let latestSignals = [];
const minimizedStrategyRows = new Set();
let strategyExecutionMinimized = false;

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function fillStrategyForm(config) {
  $("#strategyType").value = config.strategy_type || "ema_crossover";
  $("#stratSymbol").value = config.symbol || "";
  $("#stratTimeframe").value = config.timeframe || "M5";
  $("#stratVolume").value = config.volume ?? 0.01;
  $("#fastEma").value = config.fast_ema ?? 9;
  $("#slowEma").value = config.slow_ema ?? 21;
  $("#pollSeconds").value = config.poll_seconds ?? 10;
  $("#tradeEnabled").checked = Boolean(config.trade_enabled);
  $("#stopLossType").value = config.stop_loss?.type || "none";
  $("#stopLossValue").value = config.stop_loss?.value || "";
  $("#takeProfitType").value = config.take_profit?.type || "none";
  $("#takeProfitValue").value = config.take_profit?.value || "";
  $("#moneyToRisk").value = config.money_to_risk_per_trade ?? config.risk?.money_to_risk_per_trade ?? 15;
  $("#indexName").value = config.index_name || config.exchange || "NASDAQ";
  $("#strongRiskReward").value = config.risk?.strong_risk_reward_add ?? 2;
  $("#exitBeforeClose").value = config.risk?.minutes_before_market_close_exit ?? 6;
  $("#maxTradesPerDay").value = config.risk?.max_trades_per_day ?? 4;
  $("#lockoutAfterClose").value = config.risk?.lockout_after_close_minutes ?? 16;
  $("#exitAfterEntry").value = config.risk?.exit_after_entry_minutes ?? 90;
  $("#lotIncrement").value = config.quantity_config?.lot_increment ?? config.lot_increment ?? 0.01;
  $("#minimumLot").value = config.quantity_config?.minimum_lot ?? config.minimum_lot ?? 0.01;
  $("#maximumLot").value = config.quantity_config?.maximum_lot ?? config.maximum_lot ?? 0.5;
  $("#cashPerPoint").value = config.quantity_config?.cash_per_point_per_lot ?? config.cash_per_point_per_lot ?? 1;
  const savedSessions = {
    normal_signal: config.exchange_profile?.normal_session || config.exchange_details?.normal_session,
    orb60: config.orb?.or60_session || config.or60_session,
    orb30: config.orb?.or30_session || config.or30_session,
    orb3: config.orb?.orb3_session,
    after_first_candle: config.orb?.after_first_candle_session,
    strong_session: config.orb?.strong_session || config.strong_session,
    market_close_hour: config.exchange_profile?.market_close_hour,
    market_close_minute: config.exchange_profile?.market_close_minute,
    brn_multiplier: config.exchange_profile?.brn_multiple,
  };
  fillIndexSessionFields(
    savedSessions.normal_signal
      ? savedSessions
      : indexStrongSignalPresets[$("#indexName").value]?.sessions,
  );
  $("#stopLossType").dispatchEvent(new Event("change"));
  $("#takeProfitType").dispatchEvent(new Event("change"));
  $("#strategyType").dispatchEvent(new Event("change"));
}

function finishStrategyEdit() {
  editingStrategyKey = null;
  $("#startStrategyBtn").textContent = "Deploy Strategy";
  $("#cancelStrategyEditBtn").hidden = true;
}

function renderStrategies(strategies) {
  const list = strategies || [];
  $("#strategiesCount").textContent = String(list.length);

  latestStrategiesByKey = {};
  for (const strat of list) {
    latestStrategiesByKey[strat.key] = strat;
  }
  for (const key of Object.keys(strategyChartsByKey)) {
    if (!latestStrategiesByKey[key]) delete strategyChartsByKey[key];
  }
  for (const key of Array.from(minimizedStrategyRows)) {
    if (!latestStrategiesByKey[key]) minimizedStrategyRows.delete(key);
  }

  const container = $("#strategiesList");

  if (list.length === 0) {
    container.innerHTML = '<div class="strategies-empty">No strategies running. Add one above.</div>';
    return;
  }

  // Preserve existing scroll position of each log panel across re-renders.
  const scrollPositions = {};
  container.querySelectorAll(".logs").forEach((el) => {
    scrollPositions[el.dataset.key] = el.scrollTop;
  });

  container.innerHTML = "";
  for (const strat of list) {
    const rowId = strategyRowId(strat.key);
    const row = document.createElement("div");
    const rowMinimized = minimizedStrategyRows.has(strat.key);
    row.className = `strategy-row${rowMinimized ? " minimized" : ""}`;
    row.id = rowId;

    const statusLabel = strat.running ? "Running" : "Stopped";
    const liveLabel = strat.last_error ? `Error: ${strat.last_error}` : "";
    const slLabel = strat.config ? riskSummary(strat.config.stop_loss, "SL") : null;
    const tpLabel = strat.config ? riskSummary(strat.config.take_profit, "TP") : null;
    const chartState = strategyChartsByKey[strat.key] || {};
    const chartVisible = Boolean(chartState.visible);
    const chartStatus = chartState.error
      ? `Chart unavailable: ${chartState.error}`
      : chartState.candles?.length
        ? `${strat.symbol || "-"} ${strat.timeframe || ""} | last candle ${formatPanelTime(chartState.candles[chartState.candles.length - 1]?.source_time || chartState.candles[chartState.candles.length - 1]?.time)}`
        : `${strat.symbol || "-"} ${strat.timeframe || ""} | chart ready`;

    row.innerHTML = `
      <div class="strategy-row-head">
        <strong>${strat.name || "Strategy"} · ${strat.symbol || "-"} ${strat.timeframe || ""}</strong>
        <span class="meta">vol ${strat.volume ?? "-"}</span>
        <span class="meta">${statusLabel}</span>
        <span class="signal-tag">${strat.last_signal || "no signal yet"}</span>
        ${slLabel ? `<span class="risk-tag">${slLabel}</span>` : ""}
        ${tpLabel ? `<span class="risk-tag">${tpLabel}</span>` : ""}
        ${liveLabel ? `<span class="meta" style="color:var(--sell)">${liveLabel}</span>` : ""}
        <div class="row-actions">
          <button type="button" class="secondary row-minimize-btn" data-minimize-key="${strat.key}">${rowMinimized ? "Maximize" : "Minimize"}</button>
          <button type="button" class="secondary chart-btn" data-chart-key="${strat.key}">${chartVisible ? "Hide Chart" : "Show Chart"}</button>
          <button type="button" class="secondary edit-btn" data-edit-key="${strat.key}">Edit</button>
          <button type="button" class="secondary stop-btn" data-stop-key="${strat.key}" ${strat.running ? "" : "disabled"}>Stop</button>
          <button type="button" class="secondary start-btn" data-start-key="${strat.key}" ${strat.running ? "disabled" : ""}>Resume</button>
          <button type="button" class="secondary remove-btn" data-remove-key="${strat.key}" ${strat.running ? "disabled" : ""}>Delete</button>
        </div>
      </div>
      <pre class="logs" data-key="${strat.key}">${(strat.logs || [])
        .map((line) => `[${formatPanelTime(line.source_time || line.time)}] ${line.message}`)
        .join("\n")}</pre>
      <div class="strategy-chart" ${chartVisible ? "" : "hidden"}>
        <div class="strategy-chart-status" data-strategy-chart-status="${strat.key}">${chartStatus}</div>
        <div class="strategy-chart-controls" aria-label="Chart zoom controls">
          <button type="button" data-chart-zoom-key="${strat.key}" data-chart-zoom="in" title="Zoom in">+</button>
          <button type="button" data-chart-zoom-key="${strat.key}" data-chart-zoom="out" title="Zoom out">−</button>
        </div>
        <canvas data-strategy-chart-canvas="${strat.key}" aria-label="${strat.symbol || "Strategy"} ${strat.timeframe || ""} candlestick chart"></canvas>
      </div>
    `;
    container.appendChild(row);

    const logsEl = row.querySelector(".logs");
    logsEl.scrollTop = scrollPositions[strat.key] ?? logsEl.scrollHeight;
    if (chartVisible && !rowMinimized) drawStrategyChartForKey(strat.key);
  }
}

async function refreshSignalsOnly() {
  const signals = await request("/api/signals?limit=100");
  renderSignals(signals.data);
  Object.entries(strategyChartsByKey)
    .filter(([, state]) => state.visible)
    .forEach(([key]) => drawStrategyChartForKey(key));
}

async function refreshHistory() {
  const [signals, orders] = await Promise.allSettled([
    request("/api/signals?limit=100"),
    request("/api/orders?source=mt5&days=30&limit=100"),
  ]);
  if (signals.status === "fulfilled") renderSignals(signals.value.data);
  if (orders.status === "fulfilled") {
    renderOrderHistory(orders.value.data);
  } else {
    $("#ordersCount").textContent = "!";
    $("#ordersBody").innerHTML = `<tr><td colspan="6">Order history unavailable: ${orders.reason.message}</td></tr>`;
  }
}

async function refresh() {
  const status = await request("/api/status");
  setConnection(status);
  renderStrategies(status.strategies);

  if (status.mt5.package_available) {
    const [positionsResult, pendingOrdersResult] = await Promise.allSettled([
      request("/api/live-positions"),
      request("/api/pending-orders"),
    ]);
    renderPositions(positionsResult.status === "fulfilled" ? positionsResult.value.data : []);
    renderPendingOrders(pendingOrdersResult.status === "fulfilled" ? pendingOrdersResult.value.data : []);
  } else {
    renderPositions([]);
    renderPendingOrders([]);
  }

  const symbol = $("#symbol").value.trim();
  const exchangeSymbol = exchangeTimeSymbol(status, symbol);
  if (!status.mt5.package_available) {
    renderConnectionText();
    return;
  }

  let quoteUpdated = false;
  if (symbol) {
    try {
      const tick = await request(`/api/tick/${encodeURIComponent(symbol)}`);
      renderTick(tick.data);
      quoteUpdated = true;
    } catch {
      $("#bid").textContent = "-";
      $("#ask").textContent = "-";
      $("#spread").textContent = "-";
    }
  } else {
    $("#bid").textContent = "-";
    $("#ask").textContent = "-";
    $("#spread").textContent = "-";
  }

  if (!quoteUpdated && exchangeSymbol) {
    await refreshExchangeTime(exchangeSymbol);
  } else {
    renderConnectionText();
  }

}

$("#connectForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await request("/api/connect", {
      method: "POST",
      body: JSON.stringify(connectPayload()),
    });
  } catch (error) {
    // Connect failed; fall through to refresh() so the UI still reflects current state.
  }
  await refresh();
});

$("#disconnectBtn").addEventListener("click", async () => {
  await request("/api/disconnect", { method: "POST" }).catch(() => {});
  await refresh();
});

$("#symbolForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  await refresh();
});

window.addEventListener("resize", () => {
  Object.entries(strategyChartsByKey)
    .filter(([, state]) => state.visible)
    .forEach(([key]) => drawStrategyChartForKey(key));
});

$("#buyBtn").addEventListener("click", async () => {
  try {
    await request("/api/order", { method: "POST", body: JSON.stringify(tradePayload("BUY")) });
  } catch (error) {
    alert(error.message);
  }
  await refresh();
  await refreshHistory();
});

$("#sellBtn").addEventListener("click", async () => {
  try {
    await request("/api/order", { method: "POST", body: JSON.stringify(tradePayload("SELL")) });
  } catch (error) {
    alert(error.message);
  }
  await refresh();
  await refreshHistory();
});

$("#positionsBody").addEventListener("click", async (event) => {
  const ticket = event.target.dataset.close;
  if (!ticket) return;
  await request(`/api/positions/${ticket}/close`, { method: "POST" });
  await refresh();
  await refreshHistory();
});

$("#pendingOrdersBody").addEventListener("click", async (event) => {
  const ticket = event.target.dataset.cancelOrder;
  if (!ticket) return;
  if (!confirm(`Cancel pending order #${ticket}?`)) return;
  await request(`/api/orders/${ticket}/cancel`, { method: "POST" }).catch(() => {});
  await refresh();
  await refreshHistory();
});

$("#startStrategyBtn").addEventListener("click", async () => {
  try {
    const path = editingStrategyKey
      ? `/api/strategies/${encodeURIComponent(editingStrategyKey)}`
      : "/api/strategies/start";
    await request(path, {
      method: editingStrategyKey ? "PATCH" : "POST",
      body: JSON.stringify(strategyPayload()),
    });
    finishStrategyEdit();
  } catch (error) {
    alert(error.message);
  }
  await refresh();
});

$("#cancelStrategyEditBtn").addEventListener("click", finishStrategyEdit);

$("#strategiesList").addEventListener("click", async (event) => {
  const chartZoomKey = event.target.dataset.chartZoomKey;
  if (chartZoomKey) {
    const state = strategyChartsByKey[chartZoomKey];
    if (!state?.visible) return;
    const maximum = Math.min(STRATEGY_CHART_WINDOW, (state.candles || []).length);
    const current = state.candleWindow || maximum;
    const factor = event.target.dataset.chartZoom === "in" ? 1 / 1.5 : 1.5;
    state.candleWindow = clamp(
      Math.round(current * factor),
      Math.min(MIN_STRATEGY_CHART_WINDOW, maximum),
      maximum,
    );
    drawStrategyChartForKey(chartZoomKey);
    return;
  }

  const minimizeKey = event.target.dataset.minimizeKey;
  if (minimizeKey) {
    if (minimizedStrategyRows.has(minimizeKey)) {
      minimizedStrategyRows.delete(minimizeKey);
    } else {
      minimizedStrategyRows.add(minimizeKey);
    }
    await refresh();
    return;
  }

  const chartKey = event.target.dataset.chartKey;
  if (chartKey) {
    const strat = latestStrategiesByKey[chartKey];
    if (!strat) return;
    const state = strategyChartsByKey[chartKey] || (strategyChartsByKey[chartKey] = {});
    state.visible = !state.visible;
    await refresh();
    if (state.visible) await loadStrategyChart(chartKey);
    return;
  }

  const editKey = event.target.dataset.editKey;
  if (editKey) {
    const strat = latestStrategiesByKey[editKey];
    if (!strat || !strat.config) return;
    editingStrategyKey = editKey;
    fillStrategyForm(strat.config);
    $("#startStrategyBtn").textContent = "Update Strategy";
    $("#cancelStrategyEditBtn").hidden = false;
    setStrategyExecutionMinimized(false);
    $("#stratSymbol").focus();
    return;
  }

  const startKey = event.target.dataset.startKey;
  if (startKey) {
    const strat = latestStrategiesByKey[startKey];
    if (!strat || !strat.config) return;
    try {
      await request("/api/strategies/start", {
        method: "POST",
        body: JSON.stringify(configToStartPayload(strat.config)),
      });
    } catch (error) {
      alert(error.message);
    }
    await refresh();
    return;
  }

  const stopKey = event.target.dataset.stopKey;
  if (stopKey) {
    await request(`/api/strategies/${encodeURIComponent(stopKey)}/stop`, { method: "POST" }).catch(() => {});
    await refresh();
    return;
  }

  const removeKey = event.target.dataset.removeKey;
  if (removeKey) {
    if (!confirm("Delete this stopped strategy and its logs?")) return;
    await request(`/api/strategies/${encodeURIComponent(removeKey)}`, { method: "DELETE" }).catch((error) => alert(error.message));
    if (editingStrategyKey === removeKey) finishStrategyEdit();
    await refresh();
  }
});

$("#strategiesList").addEventListener("pointerdown", (event) => {
  const canvas = event.target.closest?.("[data-strategy-chart-canvas]");
  if (!canvas) return;
  const chartKey = canvas.dataset.strategyChartCanvas;
  const state = strategyChartsByKey[chartKey];
  if (!state?.visible) return;
  const point = strategyChartPointer(canvas, event);
  const zone = strategyChartPointerZone(point);
  if (!["price-scale", "time-scale"].includes(zone)) return;
  state.drag = {
    mode: zone,
    startX: event.clientX,
    startY: event.clientY,
    startPriceScaleZoom: state.priceScaleZoom || 1,
    startPanOffset: state.panOffset || 0,
    slot: state.lastSlot || 6,
  };
  canvas.setPointerCapture?.(event.pointerId);
  canvas.style.cursor = strategyChartCursor(zone, true);
  event.preventDefault();
});

$("#strategiesList").addEventListener("pointermove", (event) => {
  const canvas = event.target.closest?.("[data-strategy-chart-canvas]");
  if (!canvas) return;
  const chartKey = canvas.dataset.strategyChartCanvas;
  const state = strategyChartsByKey[chartKey];
  if (!state?.visible) return;
  const point = strategyChartPointer(canvas, event);

  if (state.drag?.mode === "price-scale") {
    const dy = event.clientY - state.drag.startY;
    state.priceScaleZoom = clamp(
      state.drag.startPriceScaleZoom * Math.exp(-dy / 120),
      MIN_PRICE_SCALE_ZOOM,
      MAX_PRICE_SCALE_ZOOM,
    );
    canvas.style.cursor = strategyChartCursor("price-scale", true);
    drawStrategyChartForKey(chartKey);
    event.preventDefault();
    return;
  }

  if (state.drag?.mode === "time-scale") {
    const dx = event.clientX - state.drag.startX;
    const slot = Math.max(2, state.drag.slot || state.lastSlot || 6);
    const candleDelta = Math.round(dx / slot);
    state.panOffset = clamp(state.drag.startPanOffset + candleDelta, 0, strategyChartMaxPan(state));
    canvas.style.cursor = strategyChartCursor("time-scale", true);
    drawStrategyChartForKey(chartKey);
    event.preventDefault();
    return;
  }

  const zone = strategyChartPointerZone(point);
  canvas.style.cursor = strategyChartCursor(zone);
  state.crosshair = {
    x: point.x,
    y: point.y,
  };
  drawStrategyChartForKey(chartKey);
});

function finishStrategyChartDrag(event) {
  const canvas = event.target.closest?.("[data-strategy-chart-canvas]");
  if (!canvas) return;
  const chartKey = canvas.dataset.strategyChartCanvas;
  const state = strategyChartsByKey[chartKey];
  if (!state?.drag) return;
  const point = strategyChartPointer(canvas, event);
  state.drag = null;
  canvas.releasePointerCapture?.(event.pointerId);
  canvas.style.cursor = strategyChartCursor(strategyChartPointerZone(point));
  drawStrategyChartForKey(chartKey);
}

$("#strategiesList").addEventListener("pointerup", finishStrategyChartDrag);
$("#strategiesList").addEventListener("pointercancel", finishStrategyChartDrag);

$("#strategiesList").addEventListener("pointerout", (event) => {
  const canvas = event.target.closest?.("[data-strategy-chart-canvas]");
  if (!canvas || canvas.contains(event.relatedTarget)) return;
  const chartKey = canvas.dataset.strategyChartCanvas;
  const state = strategyChartsByKey[chartKey];
  if (state?.drag) return;
  if (!state?.crosshair) return;
  state.crosshair = null;
  canvas.style.cursor = "crosshair";
  drawStrategyChartForKey(chartKey);
});

$("#strategiesList").addEventListener("pointerleave", () => {
  Object.entries(strategyChartsByKey).forEach(([chartKey, state]) => {
    if (state.drag || !state.crosshair) return;
    state.crosshair = null;
    drawStrategyChartForKey(chartKey);
  });
});

$("#clearSignalsBtn").addEventListener("click", async () => {
  if (!confirm("Clear all saved signals?")) return;
  await request("/api/signals", { method: "DELETE" }).catch(() => {});
  await refreshHistory();
});

function closeAllPanelMenus(except) {
  document.querySelectorAll(".panel-menu.open").forEach((menu) => {
    if (menu !== except) menu.classList.remove("open");
  });
}

function initPanelMenus() {
  // Inject a three-dot menu into every panel/band that has a .panel-head
  document.querySelectorAll(".panel, .band").forEach((container) => {
    const head = container.querySelector(".panel-head");
    if (!head || head.dataset.menuReady) return;
    head.dataset.menuReady = "true";

    const menu = document.createElement("div");
    menu.className = "panel-menu";
    menu.innerHTML = `
      <button type="button" class="panel-menu-btn" title="Panel options">⋮</button>
      <div class="panel-menu-dropdown">
        <button type="button" data-action="toggle">Minimize</button>
      </div>
    `;
    head.appendChild(menu);

    const toggleBtn = menu.querySelector(".panel-menu-btn");
    const actionBtn = menu.querySelector('[data-action="toggle"]');

    toggleBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      const isOpen = menu.classList.contains("open");
      closeAllPanelMenus();
      menu.classList.toggle("open", !isOpen);
    });

    actionBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      const collapsed = container.classList.toggle("collapsed");
      actionBtn.textContent = collapsed ? "Maximize" : "Minimize";
      menu.classList.remove("open");
    });
  });

  document.addEventListener("click", () => closeAllPanelMenus());
}

function setAllPanelsCollapsed(collapsed) {
  document.querySelectorAll(".panel, .band").forEach((container) => {
    container.classList.toggle("collapsed", collapsed);
    const actionBtn = container.querySelector('[data-action="toggle"]');
    if (actionBtn) actionBtn.textContent = collapsed ? "Maximize" : "Minimize";
  });
}

function initGlobalPanelMenu() {
  const menu = $("#globalPanelMenu");
  const btn = $("#globalPanelMenuBtn");
  if (!menu || !btn) return;

  btn.addEventListener("click", (event) => {
    event.stopPropagation();
    const isOpen = menu.classList.contains("open");
    closeAllPanelMenus();
    menu.classList.toggle("open", !isOpen);
  });

  $("#collapseAllBtn").addEventListener("click", (event) => {
    event.stopPropagation();
    setAllPanelsCollapsed(true);
    menu.classList.remove("open");
  });

  $("#expandAllBtn").addEventListener("click", (event) => {
    event.stopPropagation();
    setAllPanelsCollapsed(false);
    menu.classList.remove("open");
  });
}

function initRiskFormBehavior() {
  const slType = $("#stopLossType");
  const slValue = $("#stopLossValue");
  const tpType = $("#takeProfitType");
  const tpValue = $("#takeProfitValue");
  if (!slType || !tpType) return;

  const syncStopLoss = () => {
    const isPsar = slType.value === "psar";
    const isNone = slType.value === "none";
    slValue.disabled = isPsar || isNone;
    if (slType.value === "percent") {
      slValue.placeholder = "e.g. 1.5 (1.5% of price)";
    } else if (slType.value === "fixed") {
      slValue.placeholder = "Absolute price, e.g. 1710";
    } else {
      slValue.placeholder = "Absolute price, e.g. 1710";
    }
  };

  const syncTakeProfit = () => {
    const isNone = tpType.value === "none";
    tpValue.disabled = isNone;
    if (tpType.value === "percent") {
      tpValue.placeholder = "e.g. 2.0 (2% of price)";
    } else if (tpType.value === "risk_reward") {
      tpValue.placeholder = "e.g. 2 (2:1 reward:risk)";
    } else {
      tpValue.placeholder = "Absolute price, e.g. 1800";
    }
  };

  slType.addEventListener("change", syncStopLoss);
  tpType.addEventListener("change", syncTakeProfit);
  syncStopLoss();
  syncTakeProfit();
}

function initOrderFormBehavior() {
  const orderClass = $("#orderClass");
  const priceInput = $("#orderPrice");
  const stopPriceInput = $("#orderStopPrice");
  const targetType = $("#orderTargetType");
  const targetValue = $("#orderTargetValue");
  const buyBtn = $("#buyBtn");
  const sellBtn = $("#sellBtn");
  if (!orderClass || !targetType) return;

  const CLASS_LABELS = {
    market: { buy: "Buy", sell: "Sell" },
    limit: { buy: "Buy Limit", sell: "Sell Limit" },
    stop: { buy: "Buy Stop", sell: "Sell Stop" },
    stop_limit: { buy: "Buy Stop Limit", sell: "Sell Stop Limit" },
  };

  const syncOrderClass = () => {
    const isMarket = orderClass.value === "market";
    const isStopLimit = orderClass.value === "stop_limit";
    priceInput.disabled = isMarket;
    priceInput.placeholder = isStopLimit ? "Limit price, e.g. 1.0975" : "e.g. 1.0950";
    stopPriceInput.disabled = !isStopLimit;
    const labels = CLASS_LABELS[orderClass.value] || CLASS_LABELS.market;
    if (buyBtn) buyBtn.textContent = labels.buy;
    if (sellBtn) sellBtn.textContent = labels.sell;
  };

  const syncTarget = () => {
    const isNone = targetType.value === "none";
    targetValue.disabled = isNone;
    targetValue.placeholder = targetType.value === "risk_reward" ? "e.g. 2 (2:1 reward:risk)" : "e.g. 1.1050";
  };

  orderClass.addEventListener("change", syncOrderClass);
  targetType.addEventListener("change", syncTarget);
  syncOrderClass();
  syncTarget();
}

function initStrategyTypeBehavior() {
  const strategyType = $("#strategyType");
  if (!strategyType) return;
  const sync = () => {
    const usesEmaInputs = strategyType.value === "ema_crossover";
    $("#fastEma").disabled = !usesEmaInputs;
    $("#slowEma").disabled = !usesEmaInputs;
    $("#indexNameWrap").hidden = usesEmaInputs;
    $("#indexStrongSignalInputs").hidden = usesEmaInputs;
  };
  strategyType.addEventListener("change", sync);
  sync();
}

let indexStrongSignalPresets = {};

function fillIndexSessionFields(sessions = {}) {
  $("#normalSignalSession").value = sessions.normal_signal || "";
  $("#orb60Session").value = sessions.orb60 || "";
  $("#orb30Session").value = sessions.orb30 || "";
  $("#orb3Session").value = sessions.orb3 || "";
  $("#afterFirstCandleSession").value = sessions.after_first_candle || "";
  $("#strongSession").value = sessions.strong_session || "";
  const hour = Number(sessions.market_close_hour);
  const minute = Number(sessions.market_close_minute);
  $("#marketClose").value = Number.isFinite(hour) && Number.isFinite(minute)
    ? `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`
    : "";
  $("#brnMultiplier").value = sessions.brn_multiplier ?? "";
}

function applyIndexStrongSignalPreset(indexName, { replaceSymbol = true } = {}) {
  const preset = indexStrongSignalPresets[indexName];
  if (!preset) return;
  if (replaceSymbol || !$("#stratSymbol").value.trim()) {
    $("#stratSymbol").value = preset.instrument.suggested_symbol || "";
  }
  $("#stratTimeframe").value = preset.instrument.timeframe || "M3";
  $("#strongRiskReward").value = preset.risk.strong_risk_reward;
  $("#exitBeforeClose").value = preset.risk.exit_before_close_minutes;
  $("#maxTradesPerDay").value = preset.risk.max_trades_per_day;
  $("#lockoutAfterClose").value = preset.risk.lockout_after_close_minutes;
  $("#exitAfterEntry").value = preset.risk.exit_after_entry_minutes;
  $("#moneyToRisk").value = preset.risk.money_risk_per_trade;
  $("#lotIncrement").value = preset.quantity.lot_increment;
  $("#minimumLot").value = preset.quantity.minimum_lot;
  $("#maximumLot").value = preset.quantity.maximum_lot;
  $("#cashPerPoint").value = preset.quantity.cash_per_point_per_lot;
  fillIndexSessionFields(preset.sessions);
}

async function initIndexStrongSignalPresets() {
  const response = await request("/api/strategy-presets/index-strong-signal");
  indexStrongSignalPresets = Object.fromEntries(
    (response.data || []).map((preset) => [preset.index_name, preset]),
  );
  $("#indexName").addEventListener("change", () => {
    applyIndexStrongSignalPreset($("#indexName").value);
  });
  $("#strategyType").addEventListener("change", () => {
    if ($("#strategyType").value === "index_strong_signal" && !editingStrategyKey) {
      applyIndexStrongSignalPreset($("#indexName").value, { replaceSymbol: false });
    }
  });
  if ($("#strategyType").value === "index_strong_signal" && !editingStrategyKey) {
    applyIndexStrongSignalPreset($("#indexName").value, { replaceSymbol: false });
  }
}

function setStrategyExecutionMinimized(minimized) {
  const panel = $("#strategyExecutionPanel");
  const button = $("#toggleStrategyExecutionBtn");
  if (!panel || !button) return;
  strategyExecutionMinimized = Boolean(minimized);
  panel.classList.toggle("minimized", strategyExecutionMinimized);
  button.textContent = strategyExecutionMinimized ? "Maximize" : "Minimize";
}

function initStrategyExecutionPanel() {
  const button = $("#toggleStrategyExecutionBtn");
  if (!button) return;
  setStrategyExecutionMinimized(strategyExecutionMinimized);
  button.addEventListener("click", () => {
    setStrategyExecutionMinimized(!strategyExecutionMinimized);
  });
}

initPanelMenus();
initGlobalPanelMenu();
initRiskFormBehavior();
initOrderFormBehavior();
initStrategyTypeBehavior();
initIndexStrongSignalPresets().catch((error) => console.error(error));
initStrategyExecutionPanel();

if ($("#stratSymbol") && !$("#stratSymbol").value) {
  $("#stratSymbol").value = $("#symbol").value;
}

let liveRefreshRunning = false;
let historyRefreshRunning = false;

async function scheduledLiveRefresh() {
  if (liveRefreshRunning) return;
  liveRefreshRunning = true;
  try {
    await refresh();
    await refreshSignalsOnly().catch(() => {});
  } finally {
    liveRefreshRunning = false;
  }
}

async function scheduledHistoryRefresh() {
  if (historyRefreshRunning) return;
  historyRefreshRunning = true;
  try {
    await refreshHistory();
    await refreshVisibleStrategyCharts();
  } finally {
    historyRefreshRunning = false;
  }
}

scheduledLiveRefresh();
scheduledHistoryRefresh();
setInterval(scheduledLiveRefresh, 3000);
setInterval(scheduledHistoryRefresh, 60000);
