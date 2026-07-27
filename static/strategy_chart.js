const strategyChartsByKey = {};

const STRATEGY_CHART_WINDOW = 500;
const MIN_STRATEGY_CHART_WINDOW = 50;
const STRATEGY_CHART_PADDING = { left: 12, right: 72, top: 30, bottom: 40 };
const MIN_PRICE_SCALE_ZOOM = 0.25;
const MAX_PRICE_SCALE_ZOOM = 12;

function strategyChartWindowSize(state) {
  const available = (state.candles || []).length;
  const maximum = Math.min(STRATEGY_CHART_WINDOW, available);
  if (!available) return 0;
  state.candleWindow = clamp(
    Math.round(Number(state.candleWindow) || maximum),
    Math.min(MIN_STRATEGY_CHART_WINDOW, maximum),
    maximum,
  );
  return state.candleWindow;
}

function strategyChartMaxPan(state) {
  const candleCount = (state.candles || []).length;
  return Math.max(0, candleCount - strategyChartWindowSize(state));
}

function visibleStrategyCandles(state) {
  const allCandles = state.candles || [];
  const windowSize = strategyChartWindowSize(state);
  const maxPan = strategyChartMaxPan(state);
  state.panOffset = clamp(Math.round(Number(state.panOffset) || 0), 0, maxPan);
  state.maxPanOffset = maxPan;
  const end = allCandles.length - state.panOffset;
  const start = Math.max(0, end - windowSize);
  state.visibleStartIndex = start;
  state.visibleEndIndex = end;
  return allCandles.slice(start, end);
}

function strategyChartPointer(canvas, event) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: event.clientX - rect.left,
    y: event.clientY - rect.top,
    width: rect.width,
    height: rect.height,
  };
}

function strategyChartPointerZone(point) {
  const padding = STRATEGY_CHART_PADDING;
  if (
    point.x >= point.width - padding.right &&
    point.y >= padding.top &&
    point.y <= point.height - padding.bottom
  ) {
    return "price-scale";
  }
  if (
    point.y >= point.height - padding.bottom &&
    point.x >= padding.left &&
    point.x <= point.width - padding.right
  ) {
    return "time-scale";
  }
  return "plot";
}

function strategyChartCursor(zone, dragging = false) {
  if (zone === "price-scale") return "ns-resize";
  if (zone === "time-scale") return dragging ? "grabbing" : "ew-resize";
  return "crosshair";
}

function candleTimeKey(candle) {
  return timeKey(candle?.source_time || candle?.time);
}

function attrSelectorValue(value) {
  return String(value).replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

function signalText(signal) {
  return String(signal?.signal || "").toUpperCase();
}

function signalMatchesStrategy(signal, symbol, timeframe) {
  const direction = signalText(signal);
  if (!["BUY", "SELL"].includes(direction)) return false;
  const sameSymbol =
    signal.symbol === symbol ||
    String(signal.symbol || "").toUpperCase() === String(symbol || "").toUpperCase();
  const sameTimeframe =
    String(signal.timeframe || "").toUpperCase() === String(timeframe || "").toUpperCase();
  return sameSymbol && sameTimeframe;
}

function priceTolerance(price) {
  return Math.max(Math.abs(Number(price) || 0) * 1e-5, 0.0001);
}

function findSignalCandle(signal, candles, timeframe) {
  const signalTime = signal.source_time || signal.candle_time || signal.signal_time;
  const signalKey = timeKey(signalTime);
  if (signalKey) {
    const exact = candles.find((candle) => candleTimeKey(candle) === signalKey);
    if (exact) return exact;

    const signalMs = timestampMs(signalTime);
    const intervalMs = timeframeMilliseconds(timeframe);
    if (Number.isFinite(signalMs)) {
      for (let index = candles.length - 1; index >= 0; index -= 1) {
        const candleMs = timestampMs(candles[index].source_time || candles[index].time);
        if (!Number.isFinite(candleMs)) continue;
        const nextMs = index + 1 < candles.length
          ? timestampMs(candles[index + 1].source_time || candles[index + 1].time)
          : candleMs + intervalMs;
        const candleEndMs = Number.isFinite(nextMs) && nextMs > candleMs
          ? nextMs
          : candleMs + intervalMs;
        if (signalMs >= candleMs && signalMs < candleEndMs) return candles[index];
      }
    }
  }

  const signalPrice = Number(signal.price);
  if (!Number.isFinite(signalPrice)) return null;
  const matches = candles.filter((candle) => {
    const close = Number(candle.close);
    return Number.isFinite(close) && Math.abs(close - signalPrice) <= priceTolerance(close);
  });
  return matches.length ? matches[matches.length - 1] : null;
}

function markerForCandle(candle, candles, symbol, timeframe) {
  const calculatedSignal = String(candle?.chart_signal || "").toUpperCase();
  if (["BUY", "SELL"].includes(calculatedSignal)) {
    return {
      direction: calculatedSignal,
      score: Number.isFinite(Number(candle.chart_signal_score)) ? Number(candle.chart_signal_score) : null,
    };
  }
  if (Object.prototype.hasOwnProperty.call(candle || {}, "chart_signal")) return null;

  const candleKey = candleTimeKey(candle);
  if (!candleKey) return null;
  const marker = latestSignals.find((signal) => {
    if (!signalMatchesStrategy(signal, symbol, timeframe)) return false;
    const matched = findSignalCandle(signal, candles, timeframe);
    return matched && candleTimeKey(matched) === candleKey;
  });
  return marker ? { direction: signalText(marker), score: null } : null;
}

function drawChartSeries(context, candles, slot, padding, priceY, column, color) {
  if (!candles.some((candle) => Number.isFinite(Number(candle[column])))) return;
  context.save();
  context.strokeStyle = color;
  context.lineWidth = 1.2;
  let drawing = false;
  let sessionDay = null;
  context.beginPath();
  candles.forEach((candle, index) => {
    const value = Number(candle[column]);
    if (!Number.isFinite(value)) {
      if (drawing) {
        context.stroke();
        context.beginPath();
        drawing = false;
      }
      return;
    }
    const currentDay = String(candle.source_time || candle.time || "").slice(0, 10);
    if (drawing && sessionDay && currentDay && currentDay !== sessionDay) {
      context.stroke();
      context.beginPath();
      drawing = false;
    }
    const x = padding.left + slot * index + slot / 2;
    const y = priceY(value);
    if (!drawing) {
      context.moveTo(x, y);
      drawing = true;
    } else {
      context.lineTo(x, y);
    }
    sessionDay = currentDay;
  });
  if (drawing) context.stroke();
  context.restore();
}

function drawSignalMarker(context, x, y, label, color, direction) {
  context.save();
  context.fillStyle = color;
  context.strokeStyle = color;
  context.lineWidth = 1.2;
  context.beginPath();
  if (direction === "BUY") {
    context.moveTo(x, y - 6);
    context.lineTo(x - 5, y + 3);
    context.lineTo(x + 5, y + 3);
  } else {
    context.moveTo(x, y + 6);
    context.lineTo(x - 5, y - 3);
    context.lineTo(x + 5, y - 3);
  }
  context.closePath();
  context.fill();
  context.font = "bold 10px system-ui";
  context.textAlign = "center";
  context.textBaseline = direction === "BUY" ? "top" : "bottom";
  context.fillText(label, x, direction === "BUY" ? y + 5 : y - 5);
  context.restore();
}

function drawStrategyChartForKey(key) {
  const strat = latestStrategiesByKey[key];
  const state = strategyChartsByKey[key];
  if (!strat || !state?.visible) return;
  const escapedKey = attrSelectorValue(key);
  const canvas = document.querySelector(`[data-strategy-chart-canvas="${escapedKey}"]`);
  const status = document.querySelector(`[data-strategy-chart-status="${escapedKey}"]`);
  if (!canvas || !state.candles?.length) return;

  const candles = visibleStrategyCandles(state);
  if (!candles.length) return;
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.floor(rect.width * ratio));
  canvas.height = Math.max(1, Math.floor(rect.height * ratio));
  const context = canvas.getContext("2d");
  context.setTransform(ratio, 0, 0, ratio, 0, 0);

  const width = rect.width;
  const height = rect.height;
  const padding = STRATEGY_CHART_PADDING;
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;
  const lows = candles.map((item) => Number(item.low)).filter(Number.isFinite);
  const highs = candles.map((item) => Number(item.high)).filter(Number.isFinite);
  if (!lows.length || !highs.length || plotWidth <= 0 || plotHeight <= 0) return;
  const baseLow = Math.min(...lows);
  const baseHigh = Math.max(...highs);
  const baseRange = Math.max(baseHigh - baseLow, Math.abs(baseHigh) * 0.0001, 0.00001);
  state.priceScaleZoom = clamp(Number(state.priceScaleZoom) || 1, MIN_PRICE_SCALE_ZOOM, MAX_PRICE_SCALE_ZOOM);
  const center = (baseHigh + baseLow) / 2;
  const range = Math.max(baseRange / state.priceScaleZoom, Math.abs(center) * 0.000001, 0.00001);
  const low = center - range / 2;
  const high = center + range / 2;
  const priceY = (price) => padding.top + ((high - price) / range) * plotHeight;

  context.fillStyle = "#0b0d0f";
  context.fillRect(0, 0, width, height);
  context.font = "11px system-ui";
  context.textAlign = "left";
  context.textBaseline = "middle";

  for (let line = 0; line <= 5; line += 1) {
    const y = padding.top + (plotHeight * line) / 5;
    const price = high - (range * line) / 5;
    context.strokeStyle = "#242c34";
    context.beginPath();
    context.moveTo(padding.left, y);
    context.lineTo(width - padding.right, y);
    context.stroke();
    context.fillStyle = "#8f9dab";
    context.fillText(price.toFixed(range < 1 ? 5 : 2), width - padding.right + 8, y);
  }

  const slot = plotWidth / candles.length;
  state.lastSlot = slot;
  const bodyWidth = Math.max(2, Math.min(11, slot * 0.72));
  const strategyType = String(strat.config?.strategy_type || strat.strategy_type || "").toLowerCase();
  // ORB30 levels have no price labels and are only populated for the active
  // trading session after that day's opening range has completed.
  drawChartSeries(context, candles, slot, padding, priceY, "OrbHigh", "rgba(245, 158, 11, 0.9)");
  drawChartSeries(context, candles, slot, padding, priceY, "OrbLow", "rgba(245, 158, 11, 0.9)");
  // ST5m is supplied only by IndexStrongSignal and is deliberately an
  // unlabeled overlay so the chart remains free of extra price labels.
  if (strategyType === "index_strong_signal") {
    drawChartSeries(context, candles, slot, padding, priceY, "ST5m", "rgba(56, 189, 248, 0.95)");
  }
  candles.forEach((candle, index) => {
    const open = Number(candle.open);
    const close = Number(candle.close);
    const x = padding.left + slot * index + slot / 2;
    if (![open, close, Number(candle.high), Number(candle.low)].every(Number.isFinite)) return;
    const color = close >= open ? "#20c784" : "#f05b68";
    context.strokeStyle = color;
    context.fillStyle = color;
    context.lineWidth = Math.max(1, Math.min(2, slot * 0.12));
    context.beginPath();
    context.moveTo(x, priceY(Number(candle.high)));
    context.lineTo(x, priceY(Number(candle.low)));
    context.stroke();
    const top = priceY(Math.max(open, close));
    const bodyHeight = Math.max(1, Math.abs(priceY(open) - priceY(close)));
    context.fillRect(x - bodyWidth / 2, top, bodyWidth, bodyHeight);

    const marker = markerForCandle(candle, candles, strat.symbol, strat.timeframe);
    if (marker?.direction === "BUY") {
      const y = Math.min(height - 24, priceY(Number(candle.low)) + 14);
      const label = candle.chart_signal_label || (marker.score === null ? "BUY" : `BUY ${marker.score}`);
      drawSignalMarker(context, x, y, label, "#22c55e", "BUY");
    } else if (marker?.direction === "SELL") {
      const y = Math.max(20, priceY(Number(candle.high)) - 14);
      const label = candle.chart_signal_label || (marker.score === null ? "SELL" : `SELL ${marker.score}`);
      drawSignalMarker(context, x, y, label, "#ef4444", "SELL");
    }
  });

  context.fillStyle = "#8f9dab";
  context.textBaseline = "top";
  for (let mark = 0; mark <= 4; mark += 1) {
    const index = Math.min(candles.length - 1, Math.round((candles.length - 1) * mark / 4));
    const x = padding.left + slot * index;
    const label = formatPanelTime(candles[index].source_time || candles[index].time).slice(5, 16);
    context.fillText(label, x, height - 24);
  }

  if (state.crosshair) {
    const x = Math.max(padding.left, Math.min(width - padding.right, state.crosshair.x));
    const y = Math.max(padding.top, Math.min(height - padding.bottom, state.crosshair.y));
    const crossPrice = high - ((y - padding.top) / plotHeight) * range;
    const index = Math.max(0, Math.min(candles.length - 1, Math.round((x - padding.left - slot / 2) / slot)));
    const crossTime = formatPanelTime(candles[index]?.source_time || candles[index]?.time);

    context.save();
    context.strokeStyle = "rgba(74, 163, 255, 0.78)";
    context.lineWidth = 1;
    context.setLineDash([4, 4]);
    context.beginPath();
    context.moveTo(x, padding.top);
    context.lineTo(x, height - padding.bottom);
    context.moveTo(padding.left, y);
    context.lineTo(width - padding.right, y);
    context.stroke();
    context.setLineDash([]);

    context.fillStyle = "rgba(11, 13, 15, 0.88)";
    context.strokeStyle = "rgba(74, 163, 255, 0.65)";
    context.strokeRect(width - padding.right + 4, y - 9, 64, 18);
    context.fillRect(width - padding.right + 4, y - 9, 64, 18);
    context.fillStyle = "#dbeafe";
    context.textAlign = "left";
    context.textBaseline = "middle";
    context.fillText(crossPrice.toFixed(range < 1 ? 5 : 2), width - padding.right + 8, y);

    context.fillStyle = "rgba(11, 13, 15, 0.88)";
    const labelX = Math.min(width - padding.right - 104, Math.max(padding.left, x - 48));
    context.fillRect(labelX, height - 18, 104, 16);
    context.fillStyle = "#dbeafe";
    context.textAlign = "left";
    context.textBaseline = "middle";
    context.fillText(crossTime.slice(5, 16), labelX + 4, height - 10);
    context.restore();
  }

  if (status) {
    const last = candles[candles.length - 1];
    status.textContent = `${strat.symbol} ${strat.timeframe} | last candle ${formatPanelTime(last?.source_time || last?.time)}`;
  }
}

async function loadStrategyChart(key) {
  const strat = latestStrategiesByKey[key];
  if (!strat?.symbol || !strat?.timeframe) return;
  const state = strategyChartsByKey[key] || (strategyChartsByKey[key] = {});
  state.loading = true;
  const status = document.querySelector(`[data-strategy-chart-status="${attrSelectorValue(key)}"]`);
  if (status) status.textContent = `Loading ${strat.symbol} ${strat.timeframe} candles...`;
  try {
    const params = new URLSearchParams({
      bars: "1000",
    });
    const result = await request(`/api/strategies/${encodeURIComponent(key)}/chart?${params.toString()}`);
    state.candles = result.data || [];
    state.error = "";
    drawStrategyChartForKey(key);
  } catch (error) {
    state.candles = [];
    state.error = error.message;
    if (status) status.textContent = `Chart unavailable: ${error.message}`;
  } finally {
    state.loading = false;
  }
}

async function refreshVisibleStrategyCharts() {
  const visibleKeys = Object.entries(strategyChartsByKey)
    .filter(([, state]) => state.visible)
    .map(([key]) => key);
  await Promise.allSettled(visibleKeys.map((key) => loadStrategyChart(key)));
}
